# Phase 6.5 — Conversational memory recall

Reconstructed from `c52d48f`, tagged `phase-6.5-stable`. See the [benchmark history](../BENCHMARK.md) for recorded measurements.

## Goal

Answer “What did we discuss last time?” even when the topic exists only in a saved summary. This phase shipped ahead of the three proposed 6.4 follow-ups.

## Retrieval rules

- Use the complete saved summary up to 480 characters. Select by saved call order, local calendar date or topic. Exclude the active call and archived entries. Private calls bypass memory.
- Resolve yesterday and Monday–Sunday weeks using local creation dates. Combine keyword variants with MiniLM similarity for topic search. Return up to five summaries and keep factual recall separate.
- Surface only relevant results. If a call was never saved, acknowledge the gap. Avoid inventing dates or treating a summary as a transcript.

## Verify

With the regular server stopped, run `.venv/bin/python -m scripts.check_memory --conversations`. Seed temporary summaries with a topic near the beginning of a long entry. Ask about the last call, two saved calls ago, yesterday and the topic itself. Repeat after archiving or deleting the record. Verify private isolation. Spoken phrasing can still affect tool selection.
