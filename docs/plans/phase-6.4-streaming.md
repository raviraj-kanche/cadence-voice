# Phase 6.4 — Shared encoding and streaming Thinker

Reconstructed from `a91439c` and `fc74801`. See the [benchmark history](../BENCHMARK.md) for recorded measurements.

## 6.4.1 · Shared encoding

Reuse Fish audio features only when the session, epoch, key and exact audio match. Recompute on a mismatch. The 30-minute replay reused 116 of 116 encodings.

## 6.4.2 · Streaming Thinker

Process one-second blocks of 16,000 samples with 240 samples of overlap. Validate cached context before reuse and cancel stale generation when the caller resumes. For 10, 20 and 45 second inputs, median final input to first token fell from 299 to 56 ms. Short prompts still took about 1.1 seconds from speech end to simulated playback.

## Verify and roll back

Run `.venv/bin/python -m scripts.check_streaming`. Compare identical audio with each feature independently enabled and then together. Check block boundaries, cancellations, output quality and cache resets. Both features ship enabled. Disable either with its own flag or both with `./start.sh --no-shared-encoding --no-streaming-thinker`. Neither requires a separate MLX-Audio installation.
