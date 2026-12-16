"""MLX streaming inference for the pinned Fish Realtime1-Mini ATD checkpoint."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import mlx.core as mx
import mlx.nn as nn
from mlx_lm.models.qwen3_5 import TextModel, TextModelArgs
import numpy as np

# Pinned by setup.sh. Only the encoder architecture and mel transform are
# shared with Thinker. All detector parameters come from the ATD checkpoint.
sys.path[:0] = ["models/atd", "models/thinker"]
from audio_encoder import AudioEncoder
from fish_mel import log_mel
from decode_chain import (AggregatorParams, BG_SILENT, EV_TURN_END, VOICE_TOKENS,
                          SessionResetPolicy, TurnStateMachine, TwoChunkAggregator)


class MlxAtd:
    def __init__(self, backend):
        root = Path("models/atd")
        config = json.loads((root / "config.json").read_text())
        td = self.td = config["turn_detection"]
        if (td["chunk_frames"], td["chunk_encoder_frames"], td["feedback"],
                config["tie_word_embeddings"]) != (300, [35, 39], "none", True):
            raise ValueError("Unsupported ATD checkpoint layout")
        self.audio = AudioEncoder()
        self.audio.proj2 = nn.Linear(1280, config["audio_encoder_config"]["output_dim"])
        self.text = TextModel(TextModelArgs.from_dict(config["text_config"]))
        audio, text = {}, {}
        index = json.loads((root / "model.safetensors.index.json").read_text())
        for shard in sorted(set(index["weight_map"].values())):
            for name, weight in mx.load(str(root / shard)).items():
                if name.startswith("audio_encoder."):
                    key = name.removeprefix("audio_encoder.")
                    if key.startswith("conv2d") and key.endswith(".weight"):
                        weight = weight.transpose(0, 2, 3, 1)
                    audio[key] = weight
                else:
                    text[name.replace("model.language_model.", "model.")] = weight
        self.audio.load_weights(list(audio.items()), strict=True)
        self.text.load_weights(list(self.text.sanitize(text).items()), strict=True)
        # Only these tokens can appear as input or affect turn decisions.
        # Keep their tied embedding rows in BF16 and release the full table.
        ids = [*td["turn_token_ids"], td["turn_slot_token_id"], td["audio_start_token_id"],
               td["audio_end_token_id"], *td["state_token_ids"].values()]
        self.rows = {token: i for i, token in enumerate(ids)}
        self.table = mx.contiguous(self.text.model.embed_tokens.weight[mx.array(ids)])
        mx.eval(self.table)
        self.text.model.embed_tokens = nn.Embedding(len(ids), self.table.shape[1])
        self.text.model.embed_tokens.weight = self.table
        del text, audio
        if backend != "mlx-bf16":
            bits = {"mlx-8bit": 8, "mlx-4bit": 4}[backend]
            nn.quantize(self.text, group_size=64, bits=bits,
                        class_predicate=lambda path, layer: isinstance(layer, nn.Linear)
                        and not path.endswith(("in_proj_a", "in_proj_b")))
        self.text.eval()
        self.audio.eval()
        mx.eval(self.text.parameters(), self.audio.parameters())
        mx.clear_cache()
        self.reset()

    def reset(self):
        d = self.td["decode_defaults"]
        self.aggregator = TwoChunkAggregator(self.td["turn_token_names"],
            AggregatorParams(d["theta"], d["theta_ev"], d["tol"], tuple(d["voice_rearm"])))
        self.state_machine = TurnStateMachine(d["k_confirm"], d["max_silent_chunks"],
                                              d["confirm_extra_chunks"])
        self.policy = SessionResetPolicy(hard_limit=d["hard_reset_chunks"],
            soft_limit=d["soft_reset_chunks"], quiet_chunks=d["reset_quiet_chunks"],
            initial_state=BG_SILENT)
        self.chunk = self.quiet = 0
        self.tail = np.zeros(240, np.float32)
        self.reset_context(BG_SILENT)

    def reset_context(self, prefix):
        self.cache = self.text.make_cache()
        self.window = np.zeros((128, 300), np.float32)
        self.ctx = 0
        self.prefix = self.td["turn_token_names"].index(prefix)
        self.policy.reset(initial_state=prefix)
        if not self.state_machine.turn:
            self.aggregator.reset()
            self.state_machine.reset()

    def _forward(self, pcm, playing):
        self.window[:, :-32] = self.window[:, 32:]
        self.window[:, -32:] = log_mel(pcm)
        self.tail = pcm[-240:].copy()
        td = self.td
        audio = self.audio(mx.array(self.window))[35:39]
        state = td["state_token_ids"]["playing" if playing else "idle"]
        before = [self.prefix, self.rows[td["audio_start_token_id"]]]
        after = [self.rows[td["audio_end_token_id"]], self.rows[state]]
        embeds = mx.concatenate([self.table[mx.array(before)], audio, self.table[mx.array(after)]])
        hidden = self.text.model(None, cache=self.cache, input_embeddings=embeds[None])
        scores = (hidden[0, -1:] @ self.table[:len(td["turn_token_ids"])].T).astype(mx.float32)
        probs = np.array(mx.softmax(scores, axis=-1)[0])
        if not np.isfinite(probs).all():
            raise FloatingPointError("Non-finite ATD scores")
        self.prefix = self.rows[td["turn_slot_token_id"]]
        self.ctx += 1
        return td["turn_token_names"][int(probs.argmax())], tuple(round(float(p), 5) for p in probs)

    def run_preroll_head(self):
        while self.ctx < 3 and self.chunk == 0:
            self._forward(np.zeros(5360, np.float32), False)

    def step(self, pcm, playing=False):
        pcm = np.asarray(pcm, dtype=np.float32)
        if pcm.shape != ((5120 if self.chunk else 5360),) or not np.isfinite(pcm).all():
            raise ValueError("Invalid ATD audio frame")
        if not self.chunk:
            self.run_preroll_head()
            self._forward(np.pad(pcm[:240], (5120, 0)), False)
            self.policy.ctx_chunks = self.ctx
        else:
            pcm = np.concatenate([self.tail, pcm])
        ctx = self.ctx
        raw, probs = self._forward(pcm, playing)
        aggregated, _ = self.aggregator.step(raw, probs)
        decoded, rule = self.state_machine.step(aggregated)
        self.quiet = 0 if decoded in VOICE_TOKENS or decoded == EV_TURN_END else self.quiet + 1
        due = self.policy.check_after_chunk(raw, not self.state_machine.turn, self.quiet)
        if due:
            self.reset_context(due.prefix)
        self.chunk += 1
        return SimpleNamespace(chunk=self.chunk - 1, ctx_chunk=ctx, raw_token=raw,
                               decoded_token=decoded, probs=probs, state_machine_rule=rule,
                               reset_due=due)
