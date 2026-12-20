# Phase 6.4.4 — Optimize S2-Pro streaming

Proposed work. Targets below are acceptance criteria for a future experiment.

## Experiment

Improve sustained synthesis without changing Warm or adding a large model. Start from the Phase 6.5 replay at 1.89× real time. Reproduce the baseline on the same hardware before attributing any difference to code.

1. Profile speech token generation, residual vector quantization and waveform decoding separately. Check which stages still process the full prefix.
2. Trial bounded reuse of causal state behind a switch. Compare output against the full decoder with `.venv/bin/python -m scripts.check_decoder`. Reset state on cancel, new call and voice change.
3. Repeat the same 30-minute workload with the change off and on. Listen for clicks, clipped openings and voice drift across sentence boundaries.

## Adoption criteria

Require at least 2.2× median synthesis, zero simulated playback gaps, peak workers below 34 GiB and no regression in first playback or interruption latency. Treat 2.5–3× as a stretch goal. Keep the existing path available if quality or timing falls short.
