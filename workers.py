"""Persistent, independently cancellable Fish model workers."""
import importlib.util
import os
from pathlib import Path
import re
import sys
import time
import traceback
import threading
import multiprocessing as mp

import numpy as np


DEFAULT_ATD = "mlx-4bit"

DELIVERY = {
    "gentle": "[softly, slightly breathy, unhurried]",
    "playful": "[with a playful smile, lively pace]",
    "clear": "[warm, clear and measured, careful enunciation]",
    "warm": "[warm, relaxed conversational tone]",
}
STYLE = re.compile(r"\[(" + "|".join(DELIVERY) + r")\]\s*", re.I)
ACCENT = "[speaking American English with a standard US accent]"


def voiced_phrases(phrases):
    """Carry delivery across a reply, keeping cues out of spoken history."""
    style = "warm"
    first = True
    for phrase in phrases:
        cue = STYLE.match(phrase)
        if cue:
            style = cue[1].lower()
        clean = STYLE.sub("", phrase).strip()
        if clean:
            breath = " [inhale]" if first and style == "gentle" and len(clean) >= 45 else ""
            yield clean, f"{ACCENT} {DELIVERY[style]}{breath} {clean}"
            first = False


class Detector:
    def __init__(self, backend=DEFAULT_ATD):
        sys.path[:0] = ["models/atd", "vendor/realtime/realtime/atd_server"]
        from events import TurnEvents, SHORT
        self.events = TurnEvents
        self.short = SHORT
        if backend == "torch":
            self._load_torch()
        else:
            from mlx_atd import MlxAtd
            self.engine = MlxAtd(backend)
        self.engine.step(np.zeros(5360, np.float32))
        self.reset()

    def _load_torch(self):
        from streaming_engine import AtdStreamingEngine, AutoModel
        from unittest.mock import patch
        from functools import partial
        from transformers.models.qwen3_5 import modeling_qwen3_5 as qwen
        import torch

        # The pinned engine requests FP32 on all non-CUDA devices. Override
        # only its checkpoint load, before the first transfer to unified memory.
        load = AutoModel.from_pretrained
        def load_bf16(*args, **kwargs):
            kwargs["dtype"] = torch.bfloat16
            return load(*args, **kwargs)

        with patch.object(AutoModel, "from_pretrained", load_bf16):
            self.engine = AtdStreamingEngine("models/atd", device="mps", preroll_chunks=4)
        # Each detector tick contains exactly eight tokens. Avoid padding the
        # triangular solve to 64 and keep the original weight precision.
        qwen.torch_chunk_gated_delta_rule = partial(qwen.torch_chunk_gated_delta_rule, chunk_size=8)
        self.engine.dtype = torch.bfloat16

    def reset(self):
        self.engine.reset()
        self.overlap = 0
        self.turns = self.events()
        self.engine.run_preroll_head()

    def step(self, pcm, playing):
        step = self.engine.step(pcm, playing=playing)
        events = self.turns.step(step.chunk, self.short[step.decoded_token], step.state_machine_rule, playing)
        if step.reset_due:
            self.turns.context_reset(step.reset_due.reason, step.ctx_chunk)
        # Stop playout on confident speech while leaving turn boundaries to
        # Fish's state machine. Backchannels and third-party sounds stay excluded.
        # A single ambiguous speech frame may be the start of "mm-hmm".
        # A true turn_start still cancels immediately in the call controller.
        candidate = (playing and not events and self.short[step.decoded_token] == "speak"
                     and self.short[step.raw_token] in ("speak", "taken") and max(step.probs) >= .65)
        self.overlap = self.overlap + 1 if candidate else 0
        if candidate and (max(step.probs) >= .80 or self.overlap >= 2):
            events.append({"type": "interrupt"})
        return events, step.decoded_token


class Thinker:
    def __init__(self):
        import mlx.core as mx
        import mlx_lm.models
        from mlx_lm import load
        from transformers import AutoTokenizer

        path = "models/thinker"
        sys.path.insert(0, path)
        from audio_encoder import load_encoder
        # Resolve the port's relative imports without modifying site-packages.
        name = "mlx_lm.models.fish_omni"
        spec = importlib.util.spec_from_file_location(name, path + "/fish_omni_shim.py")
        shim = importlib.util.module_from_spec(spec)
        sys.modules[name] = shim
        spec.loader.exec_module(shim)
        self.tokenizer = AutoTokenizer.from_pretrained(path)
        self.model, _ = load(path)
        self.encoder = load_encoder(path + "/audio_encoder.safetensors")
        self.pad = self.tokenizer.convert_tokens_to_ids("<|audio_pad|>")
        self.mx = mx
        self.history = {}
        list(self.reply(0, np.zeros(16000, np.float32), [], lambda: False, 2))
        self.history.clear()

    def reply(self, key, pcm, history, cancelled, limit=128):
        from fish_mel import log_mel
        from mlx_lm.models.cache import make_prompt_cache

        mx = self.mx
        features = self.encoder(mx.array(log_mel(pcm)))
        mx.eval(features)
        messages = [dict(role="system", content=(
            "You are a conversational voice assistant. Answer the speaker directly. "
            "Listen for the speaker's mood. Talk like a close friend, with contractions, "
            "natural pauses and one or two short sentences. Respond to specific details. "
            "Skip stock openings, forced questions, filler and markdown. "
            "Match the energy of the speaker without assuming how they feel. "
            "Start with [gentle] for comfort or quiet moments, [playful] for shared humor "
            "or celebration, [clear] for numbers or instructions. Say numbers naturally. "
            "For everyday conversation just answer directly. Use at most one cue per reply. "
            "Use no other stage directions."))]
        audio = []
        self.history = {k: self.history[k] for k, _ in history if k in self.history}
        self.history[key] = features
        for index, answer in history + [(key, "")]:
            if index not in self.history:
                continue
            clip = self.history[index]
            audio.append(clip)
            content = "<|audio_start|>" + "<|audio_pad|>" * len(clip) + "<|audio_end|>"
            messages.append(dict(role="user", content=content))
            if answer:
                messages.append(dict(role="assistant", content=answer))
        tok = self.tokenizer
        prompt = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True,
                                         enable_thinking=False)
        ids = np.array(tok.encode(prompt, add_special_tokens=False))
        mask = ids == self.pad
        frames = mx.concatenate(audio)
        if mask.sum() != len(frames):
            raise ValueError("Unexpected audio token count")
        indices = np.clip(mask.cumsum() - 1, 0, len(frames) - 1)
        tokens = mx.array(ids)[None]
        embedding = self.model.language_model.model.embed_tokens(tokens)
        embedding = mx.where(mx.array(mask)[None, :, None], frames[mx.array(indices)][None], embedding)
        cache = make_prompt_cache(self.model)
        pending = []
        for i in range(limit):
            if cancelled():
                return
            logits = self.model(tokens, cache=cache, input_embeddings=embedding)
            embedding = None
            tokens = mx.argmax(logits[:, -1, :], axis=-1)[:, None]
            token = tokens.item()
            if token == tok.eos_token_id:
                break
            pending.append(token)
            text = tok.decode(pending, skip_special_tokens=True)
            if "<think>" in text or "<tool_call>" in text:
                return
            # Keep clauses together for prosody. Split long sentences only at
            # punctuation or between words, never inside a subword token.
            # Let the voice model phrase a short reaction and its follow-up together.
            if ((len(STYLE.sub("", text).strip()) > 32 and re.search(r"[.!?。！？]\s*$", text))
                    or (len(text) >= 105 and text.endswith((",", ";", ":")))):
                if text.strip():
                    yield text.strip()
                pending.clear()
            elif len(text) >= 145 and " " in text.strip():
                phrase, rest = text.rsplit(" ", 1)
                yield phrase.strip()
                pending = tok.encode(rest, add_special_tokens=False)
        if pending:
            tail = tok.decode(pending, skip_special_tokens=True).strip()
            if tail:
                yield tail


def textured(audio, seed, rasp):
    """Add small irregular changes in timing and amplitude at glottal timescales."""
    if not rasp or not len(audio):
        return audio
    from scipy.signal import butter, sosfilt
    # Use the same modulation across successive decoded prefixes.
    rng = np.random.default_rng(seed)
    steps = np.arange(0, len(audio) + 280, 280)
    timing, gain = rng.uniform(-1, 1, (len(steps), 2)).T
    t = np.arange(len(audio))
    # Leave sibilants alone and ease in the texture below 3 kHz.
    body = sosfilt(butter(2, 3000, fs=44100, output='sos'), audio)
    shifted = np.interp(t + 5 * np.interp(t, steps, timing), t, body)
    amount = rasp / 60
    result = audio + amount * (.55 * (shifted - body) + .32 * np.interp(t, steps, gain) * body)
    return np.tanh(result * 1.14).astype(np.float32)


class PhraseDecoder:
    """Stream a single S2-Pro phrase without rerunning the DAC over old audio."""

    def __init__(self, codec, rasp):
        self.codec = codec
        self.rasp = rasp
        self.seed = time.monotonic_ns()
        self.cursor = 0
        self.frames = 0
        self.tail = None

    def packet(self, codes, final):
        frames = codes.shape[-1]
        if frames == self.frames and final:
            return self.tail
        # RVQ attention needs the full causal prefix. The waveform CNN needs
        # only 19 preceding latent steps for the pinned 8/8/4/2 strides.
        # Leave 24, plus the one 512-sample step held for the final packet.
        # Rasp filtering currently depends on the entire waveform.
        offset = 0 if self.rasp else max(0, self.cursor // 512 - 24)
        z = self.codec.rvq(codes[None, :, :])
        audio = np.asarray(self.codec.decoder(z[:, offset:, :])[0, :, 0], dtype=np.float32)
        audio = textured(audio, self.seed, self.rasp)
        end = len(audio) if final else len(audio) - 512
        start = self.cursor - offset * 512
        self.cursor = offset * 512 + end
        self.frames = frames
        self.tail = audio[end:].copy()
        return audio[start:end]


class Voice:
    def __init__(self):
        import mlx.core as mx
        from transformers import AutoTokenizer
        from fish_speech_mlx.load_weights import load_model
        from fish_speech_mlx.generate import build_voice_prefix, prefill_voice
        from fish_speech_mlx.dac_decoder import FishCodecDecoder, load_codec_weights
        from fish_speech_mlx.e2e_pipeline import encode_reference

        path = Path("models/speech").resolve()
        self.tokenizer = AutoTokenizer.from_pretrained(str(path))
        self.model = load_model(path, quantize="int4")
        self.codec = FishCodecDecoder()
        load_codec_weights(self.codec, mx.load(str(path / "codec.safetensors")))
        voice = Path(__file__).resolve().parent / "voices" / "warm.wav"
        transcript = voice.with_suffix(".txt").read_text().strip()
        codes = encode_reference(voice, transcript, path)["codes"]
        self.cache = prefill_voice(self.model, build_voice_prefix(mx.array(codes), transcript, self.tokenizer))
        self.speak("Ready.", lambda: False)

    def speak(self, text, cancelled, emit=None, rasp=0):
        from fish_speech_mlx.generate import generate, build_text_suffix, GenerationConfig
        prompt = build_text_suffix(text, self.tokenizer)
        size = len(self.tokenizer.encode(text, add_special_tokens=False))
        decoder = PhraseDecoder(self.codec, rasp)

        def decode(prefix, final=False):
            if cancelled():
                return
            audio = decoder.packet(prefix, final)
            if emit and not cancelled() and len(audio):
                emit(audio, final)

        codes, metrics = generate(self.model, prompt, GenerationConfig(max_new_tokens=420),
                                  voice_cache=self.cache, text_token_count=size, cancelled=cancelled,
                                  on_frames=decode)
        if cancelled():
            return None
        if not metrics["n_tokens"]:
            raise RuntimeError("S2-Pro returned no audio")
        decode(codes, final=True)


def worker(role, inbox, outbox, generation, detecting, atd_backend):
    # Queues may remain open after an abrupt server exit. Release Metal
    # allocations even if the worker is blocked waiting for its next job.
    def watch_parent():
        mp.parent_process().join()
        os._exit(0)

    threading.Thread(target=watch_parent, daemon=True).start()
    try:
        if role == "atd" and atd_backend == "torch":
            import torch
            clear_cache = torch.mps.empty_cache
        else:
            import mlx.core as mx
            mx.set_cache_limit(512 * 1024**2)
            clear_cache = mx.clear_cache
        engine = Detector(atd_backend) if role == "atd" else {"thinker": Thinker, "voice": Voice}[role]()
        clear_cache()
        outbox.put(("ready", role, os.getpid()))
        while True:
            key, request = inbox.get()
            def cancelled():
                while role != "atd" and detecting.is_set() and key == generation.value:
                    time.sleep(.002)
                return key != generation.value
            if request is None:
                if role == "atd":
                    engine.reset()
                elif role == "thinker":
                    engine.history.clear()
                clear_cache()
                continue
            start = time.monotonic()
            if role == "atd":
                detecting.set()
                try:
                    events, token = engine.step(*request)
                finally:
                    detecting.clear()
                outbox.put(("events", key, events, token, time.monotonic() - start))
            elif cancelled():
                continue
            elif role == "thinker":
                for phrase in voiced_phrases(engine.reply(key, *request, cancelled)):
                    outbox.put(("phrase", key, phrase))
                outbox.put(("done", key))
            else:
                (clean, prompt), rasp = request
                def emit(samples, final):
                    outbox.put(("audio", key, clean if final else "", samples, time.monotonic() - start))
                engine.speak(prompt, cancelled, emit, rasp)
    except Exception:
        outbox.put(("error", role, traceback.format_exc()))
        raise
