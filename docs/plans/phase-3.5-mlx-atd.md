# Phase 3.5 — MLX turn detection

Reconstructed from `4b24f33`. See the [benchmark history](../BENCHMARK.md) for recorded measurements.

## Goal and rollout

Move Fish turn detection to MLX 4-bit by default while keeping the PyTorch backend available. Keep the same turn decisions and compare latency while the voice worker is busy.

## Verify

Run `.venv/bin/python -m scripts.check_atd mlx-4bit` and, with the fallback environment installed, `.atd/bin/python -m scripts.check_atd torch`. Compare all 26 reference decisions before testing a live interruption.

The original MLX run matched all 26 decisions. Concurrent median and p95 were 41 and 54 ms versus 109 and 124 ms for PyTorch. Peak worker footprint was 29.8 GiB with MLX. Use `./start.sh --atd-backend torch` to reproduce the fallback.
