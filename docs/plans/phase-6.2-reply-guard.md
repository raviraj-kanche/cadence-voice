# Phase 6.2 — Prevent repeated replies

Reconstructed from `cbede67`. See the [benchmark history](../BENCHMARK.md) for recorded measurements.

## Goal and design

Stop a looping answer before it fills the speech queue. The [reply guard](../../src/cadence/reply_guard.py) normalizes words and tracks recent sentences across packet boundaries. It forwards the safe prefix and drops the repetition. Prompt history keeps caller turns and replaces older identical long answers with a marker.

Bound voice generation independently. Apply sampling to spoken replies while keeping tool calls and memory extraction deterministic.

## Verify

Run `.venv/bin/python -m unittest discover -s tests -p test_reply_guard.py`. Exercise repeated sentences split across packets, valid short replies and a fresh question after a stopped reply. A semantic paraphrase can still evade a word-based guard.
