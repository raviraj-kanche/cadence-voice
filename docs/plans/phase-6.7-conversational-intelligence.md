# Phase 6.7 — Conversational intelligence and memory quality

## Goal

Make saved calls easy to recognize, resume the right discussion on request and stop clear loops. Keep Warm, local inference and private mode. Leave changes to expressive delivery and microphone filtering for Phase 6.8.

## Behavior

- The existing Thinker generates a 3–7 word title from an eligible, cleaned summary while idle. Process one job at a time when normal calls end or Memory loads. Drop stale results after edits and use the cleaned preview if generation fails. The original summary remains searchable. Titles are display metadata and never supply evidence for answers.
- Both clients can search titles. The Mac sidebar opens the original summary. The optional memory response field is `title`. Status includes `title_revision` so clients can refresh independently of saved-turn counters.
- Permit a discussion alongside a separately accepted fact when the two are independent. Exclude names, corrections, uncertain proposals and overlapping details. Keep the final meaningful question in the summary when possible.
- Use relevant facts naturally. Only resume when asked. Prefer the current conversation and acknowledged playback. For an unqualified cross-call continuation, the internal `resume` lookup returns the last meaningful fragment. Advance it directly or ask for clarification if ambiguous. Answer recap and date requests from the matching saved records. Retry a recognized unsupported opening denial once using the original audio. No new transcript or recording is stored.
- Compare at most eight prior sentences within a reply. Require eight words, conservative content agreement, lexical overlap and MiniLM cosine similarity of at least 0.95. Preserve meaningful changes and explicit repeats. Keep exact loop protection when MiniLM is unavailable. Allow a deliberate second copy while bounding repeated cycles.

## Rollout and rollback

The three server environment variables default to 1. Set any to 0 independently before starting the engine. Restart to change settings.

```bash
CADENCE_TITLES=0 CADENCE_CONTINUITY=0 CADENCE_SEMANTIC_GUARD=0 ./start.sh --no-browser
```

The first memory access upgrades schema 7 to 8 with a nullable title. Before migration, Cadence creates an owner-only SQLite backup beside the database and runs a consistency check. Existing summaries keep their text and timestamps. A backup may contain deleted details. Protect it like the live database.

For rollback, prefer turning off individual switches. An older server cannot read schema 8. For a full rollback quit Cadence, preserve the new database separately, restore the matching pre-phase-6.7 SQLite backup and use the pre-phase-6.7 source tag. Restoring an earlier snapshot omits newer saves.

## Acceptance

Target at least 27 relevant titles from 30 summaries and 38 correct first results from 40 scripted queries. Check missing and deleted records, deliberate repeats, changed meanings, private isolation, interrupted stories and a median latency increase of at most 50 ms. Use temporary databases for replays. Keep tests separate from normal calls.

```bash
.venv/bin/python -m unittest discover -s tests
node --test tests/test_memory_ui.cjs
.venv/bin/python -m scripts.check_phase67
.venv/bin/python -m scripts.check_phase67 --resume
.venv/bin/python -m scripts.check_memory --conversations
```

See [benchmark results](../BENCHMARK.md#phase-67) for the measurements and limits.
