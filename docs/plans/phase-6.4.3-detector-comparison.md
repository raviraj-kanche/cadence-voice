# Phase 6.4.3 — Compare turn detectors

Proposed work. Targets below are acceptance criteria for a future experiment.

## Experiment

Compare the [current Fish detector](../../src/cadence/inference/mlx_atd.py) with the [Neywa Labs MLX-Audio](https://github.com/Neywa-Labs/mlx-audio) implementation in an isolated environment. Record revisions, precision, power mode and warmup. Hold audio, frame boundaries and concurrent synthesis constant.

1. Establish a baseline with `.venv/bin/python -m scripts.check_atd mlx-4bit`. Compare all 26 reference decisions frame by frame.
2. Replay silence, short acknowledgments and deliberate interruptions during speech. Count false stops, missed interruptions and queued frames.
3. Compare repeated runs under load. Target median below 40 ms and p95 below 70 ms with no loss in decision quality.

Keep the current default unless the candidate passes and improves measured performance. Document any mismatches and retain a switch back to the existing detector.
