"""Isolated detector replay. Run with the backend's own Python interpreter."""
import json
from pathlib import Path
import sys
import time

import numpy as np
import soundfile as sf


def check(backend):
    from src.cadence.workers import Detector
    detector = Detector(backend)
    root = Path("models/atd/examples")
    pcm, rate = sf.read(root / "sample_speech.wav", dtype="float32")
    assert rate == 16000
    expected = [json.loads(line)["decoded"] for line in
                (root / "reference_chunks_preroll4.jsonl").read_text().splitlines()]
    times, errors = [], []
    for i, token in enumerate(expected):
        start = time.perf_counter()
        _, actual = detector.step(pcm[i*5120 + (240 if i else 0):(i+1)*5120+240], False)
        times.append(1000 * (time.perf_counter() - start))
        if actual != token:
            errors.append((i, actual, token))
    print(backend, len(expected)-len(errors), "/", len(expected), errors,
          "median/p95 ms", np.percentile(times, [50, 95]), flush=True)
    assert not errors
    from scipy.signal import resample_poly
    ack, rate = sf.read("voices/mm-hmm.wav", dtype="float32")
    ack = resample_poly(ack, 16000, rate)
    # Deterministic acoustic proxies only. Real-room sounds still need listening tests.
    rng = np.random.default_rng(6)
    cough = rng.normal(0, .09, 3200) * np.hanning(3200)
    t = np.arange(2400) / 16000
    laugh = np.tile(np.r_[.14 * np.sin(2*np.pi*(310-230*t)*t) * np.hanning(len(t)),
                          np.zeros(1200)], 2)
    for label, clip in [("ack", ack), ("noise burst", cough), ("laugh pulses", laugh),
                        ("speech", pcm[:5120*15])]:
        detector.reset()
        audio = np.pad(clip.astype(np.float32), (5120*3, 5120*7 + 240))
        events, tokens = [], []
        for i in range((len(audio)-240)//5120):
            frame = audio[i*5120 + (240 if i else 0):(i+1)*5120+240]
            result, token = detector.step(frame, True)
            tokens.append(detector.short[token])
            if i < 3:
                assert not result and detector.short[token] == "silent"
            events.extend((i, e["type"]) for e in result)
        print(label, events)
        if label == "speech":
            assert events[0] == (6, "turn_start")
            assert events[-1] == (23, "turn_end")
        elif label == "ack":
            assert "backchannel" in tokens and not events, events
        else:
            assert not events, events

    # Force both reset paths without waiting for a ten-minute session.
    for reason in ("quiet", "hard"):
        detector.reset()
        engine = detector.engine
        policy = engine.reset_policy if backend == "torch" else engine.policy
        policy.soft_limit = 4
        policy.hard_limit = 7 if reason == "hard" else 10
        policy.quiet_chunks = 8 if reason == "hard" else 2
        for i in range(4):
            step = engine.step(np.zeros(5120 if i else 5360, np.float32))
            assert step.chunk == i
            if step.reset_due:
                assert step.reset_due.reason == reason
                follow = engine.step(np.zeros(5120, np.float32))
                assert follow.ctx_chunk == 0 and follow.chunk == i+1
                break
        else:
            raise AssertionError("Missing context reset")
    print("Context resets passed")


if __name__ == "__main__":
    check(sys.argv[1])
