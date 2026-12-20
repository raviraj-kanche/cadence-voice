"""Compare streamed DAC output to full-prefix decoding on local Metal."""
import time

import mlx.core as mx
import numpy as np
from fish_speech_mlx.dac_decoder import FishCodecDecoder, load_codec_weights
from src.cadence.workers import PhraseDecoder, textured


def check():
    mx.set_cache_limit(512 * 1024**2)
    codec = FishCodecDecoder()
    load_codec_weights(codec, mx.load("models/speech/codec.safetensors"))
    codes = mx.array(np.random.default_rng(17).integers(0, 1024, (10, 245), dtype=np.int32))
    for length, rasp in [(16, 0), (53, 0), (76, 30), (245, 0), (245, 0)]:
        steps = [n for n in [16, 32, 52, *range(76, length+1, 28)] if n <= length]
        decoder = PhraseDecoder(codec, rasp)
        ticks = steps + [length]
        start = time.monotonic()
        expected = []
        cursor = 0
        for i, n in enumerate(ticks):
            audio = np.asarray(codec(codes[:, :n])[0], dtype=np.float32)
            end = len(audio) if i == len(steps) else len(audio)-512
            expected.append(textured(audio, decoder.seed, rasp)[cursor:end])
            cursor = end
        baseline = time.monotonic() - start
        start = time.monotonic()
        actual = [decoder.packet(codes[:, :n], i == len(steps)) for i, n in enumerate(ticks)]
        elapsed = time.monotonic() - start
        assert [len(a) for a in actual] == [len(a) for a in expected]
        diff = np.concatenate(actual) - np.concatenate(expected)
        peak = np.max(np.abs(diff))
        print(f"{length} frames, rasp={rasp}, full {baseline:.3f}s, streamed {elapsed:.3f}s, peak error {peak:.7f}", flush=True)
        assert peak < 1e-4


if __name__ == "__main__":
    check()
