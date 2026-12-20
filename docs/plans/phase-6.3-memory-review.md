# Phase 6.3 — Selective memory and review

Reconstructed from `f592151`. See the [benchmark history](../BENCHMARK.md) for recorded measurements.

## Saving and review

Keep durable facts, preferences, plans and meaningful summaries. Skip small talk, passing moods and sensitive information. Require explicit confirmation for existing and newly detected names. Keep uncertain corrections and low-confidence proposals below 0.8 out of recall until reviewed. Merge exact duplicates and offer similar items for review.

## Ranking

Weight importance at 40%, frequency at 25%, recency at 20% and confidence at 15%. Count distinct calls up to five. Recency halves after 180 days for facts and preferences, 30 for plans and 14 for summaries. Older items remain searchable. Respect pins and avoid reinforcing a fact just because the assistant repeated it.

## Verify

Run `node tests/test_memory_ui.cjs` and `.venv/bin/python -m unittest discover`. Check a pending name before and after confirmation, a rejected correction, an old searchable plan and a private call. Inspect the [memory implementation](../../src/cadence/memory/) when changing ranking or migration behavior.
