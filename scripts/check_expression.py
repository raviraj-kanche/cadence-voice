"""Offline synthetic tests of delivery choices and S2-Pro output. No audio devices."""
import argparse
from pathlib import Path

import numpy as np
from benchmarks.benchmark import question
from src.cadence.workers import Thinker, Voice, voiced_phrases

CASES = [
    "What is the capital of France?",
    "I got the job! They just called me and I can't believe it!",
    "I had a lovely quiet morning with my family.",
    "My dog died yesterday and I really miss him.",
    "Say I can't believe you did that in an angry voice.",
    "Say I can't believe you did that in a sad voice.",
    "Say I can't believe you did that in a happy voice.",
    "Say I can't believe you did that in an excited voice.",
    "Say I can't believe you did that in a normal voice.",
    "What did we talk about in our last call?",
    "Forget my favorite color.",
    "I am angry about what happened at work today.",
    "My sister just had a baby! I'm so happy for her!",
]


def choices(conversation=False):
    thinker = Thinker()
    history = []
    for i, text in enumerate(CASES[:9] if conversation else CASES, 1):
        pcm = np.frombuffer(question(text), "<i2").astype(np.float32) / 32768
        if not conversation:
            thinker.reset_context()
        thinker.mx.random.seed(41)
        reply = thinker.reply(i, pcm, history, lambda: False, 96, memory=[])
        if conversation:
            phrases = list(reply)
            print(i, phrases, flush=True)
            history.append((i, " ".join(clean for clean, _ in voiced_phrases(phrases))))
        else:
            print(i, next(reply, ""), flush=True)
        reply.close()


def measure(pcm):
    from scipy.signal import find_peaks
    # Approximate F0 from voiced windows only. Not a perceptual mood score.
    audio = pcm[:len(pcm)//4*4].reshape(-1, 4).mean(axis=1)
    pitches = []
    for window in np.lib.stride_tricks.sliding_window_view(audio, 512)[::110]:
        if np.mean(window**2) < .0001:
            continue
        spectrum = np.fft.rfft(window - window.mean(), n=1024)
        ac = np.fft.irfft(abs(spectrum)**2)
        peaks, _ = find_peaks(ac[:140], height=.48*ac[0])
        peaks = peaks[peaks >= 25]
        if len(peaks):
            pitches.append(11025 / peaks[np.argmax(ac[peaks])])
    if not pitches:
        raise ValueError("No voiced windows")
    return np.array([len(pcm)/44100, 10*np.log10(np.mean(pcm**2)), *np.percentile(pitches, [10,50,90])])


def render(preview=False):
    import mlx.core as mx
    mx.set_cache_limit(512 * 1024**2)
    voice = Voice()
    line = "I can't believe you did that. I never saw it coming."
    print("Mood, seconds, RMS dBFS, approximate pitch p10/median/p90 Hz")
    clips = []
    for style in ("warm", "happy", "excited", "sad", "angry", "empathy"):
        clean, prompt = next(voiced_phrases([f"[{style}] {line}"]))
        results = []
        for seed in (41, 76, 103):
            mx.random.seed(seed)
            audio = []

            def collect(samples, final, capped):
                if capped:
                    raise RuntimeError("Voice budget exceeded")
                audio.append(samples.copy())

            voice.speak(prompt, lambda: False, collect, spoken=clean)
            pcm = np.concatenate(audio)
            results.append(measure(pcm))
            if preview and seed == 41:
                clips.extend([pcm, np.zeros(33075, np.float32)])
        print(style, np.round(np.median(results, axis=0), 2), flush=True)

    if preview:
        import soundfile as sf
        output = Path("voices/warm-expression-preview.wav")
        samples = np.concatenate(clips)
        sf.write(output, samples / max(1, np.max(np.abs(samples)) * 1.01), 44100)
        print(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--render", action="store_true")
    group.add_argument("--preview", action="store_true")
    group.add_argument("--conversation", action="store_true")
    args = parser.parse_args()
    if args.render or args.preview:
        render(args.preview)
    else:
        choices(args.conversation)
