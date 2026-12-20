# Phase 6.1 — Memory reliability

Reconstructed from `656b2b2` and `cb8fdd9`. See the [benchmark history](../BENCHMARK.md) for recorded measurements.

## Goal

Protect the final confirmed turn during hangup and make it possible to distinguish a failed write from a recall miss.

## Changes

Drain pending audio at hangup, allow confirmed memory jobs to finish before unloading workers, retry malformed extraction output and verify committed data. Report save outcomes and failures. Keep private calls outside persistent memory. Phase 6.3 supersedes the original identity rules.

## Verify

With the normal server stopped, run `.venv/bin/python -m scripts.check_memory --hangup` and repeat with `--search`. Use a synthetic preference in the final turn. Check the save outcome, reopen storage and retrieve it from a fresh call. Verify that private calls leave no records.
