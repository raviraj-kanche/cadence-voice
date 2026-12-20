# Phase 3 — Memory footprint and playback

Reconstructed from `b3653c5`. See the [benchmark history](../BENCHMARK.md) for recorded measurements.

## Goal

Reduce unified memory pressure and avoid decoding the same waveform repeatedly during long replies.

## Changes

Load the PyTorch turn detector directly in BF16. Reuse waveform context for incremental decoding and retain the full waveform where the rasp filter needs it. Measure macOS physical footprint across workers. Idle usage fell from 50.3 to 33.8 GiB.

## Verify

Run `.venv/bin/python -m scripts.check_decoder`. Compare the same codec frames against full decoding and inspect the maximum sample difference. The 245-frame trial took 0.616 s versus 2.503 s for decoding alone. Check playback gaps separately under concurrent synthesis before reducing packet size.
