# Phase 4 — Persistent Memory and Personalization

**Status** — Planned for later implementation.

## Summary

Cadence will remember useful facts, preferences and conversations across calls and Mac restarts. Memory will be automatic, single-user, entirely local and manageable through the existing dashboard.

The current `warm.wav` voice, three Fish models and full-duplex behavior will remain unchanged.

## 1. Local memory architecture

| Component | Purpose |
|---|---|
| SQLite | Store facts, preferences and conversation summaries |
| [MiniLM MLX 4-bit](https://huggingface.co/mlx-community/all-MiniLM-L6-v2-4bit) | Find semantically related memories |
| Fish Thinker | Extract useful information and summarize conversations |
| Background processing | Keep memory maintenance off the live conversation path |

- Store the database under `~/Library/Application Support/Cadence/` with owner-only permissions.
- Retain no raw recordings, audio features or complete transcripts on disk.
- Download the embedding model during setup and run offline afterward.
- Keep memory data and personal information outside Git.

## 2. Intelligent conversation memory

- Automatically extract durable personal facts, preferences, interests, ongoing projects and future plans from confirmed user turns.
- Generate short conversation summaries using completed turns and only assistant phrases confirmed as heard.
- Preload relevant personal information and recent summaries when a call starts.
- Extract conversation topics in the background using the existing Thinker. Retrieve up to five relevant memories using embedding similarity for subsequent replies.
- Support explicit recall questions through an on-demand Thinker retrieval step, including the first question of a new call.
- Merge duplicate memories and supersede outdated information when the user provides a correction.
- Exclude credentials, financial account numbers and sensitive information from automatic storage.
- Use remembered context to personalize tone and responses without inventing emotional states.

## 3. Dashboard and privacy

Add a **Memory** panel to the current interface with the following controls.

- View, search, edit and delete individual memories.
- Browse previous conversation summaries.
- Display when a memory was created or updated.
- Delete all saved memories with confirmation.
- Enable **Private Call** before starting a conversation. Private calls bypass memory retrieval and persistence entirely.

Support spoken requests such as “Remember that I prefer black coffee,” “What do you remember about me?” and “Forget my coffee preference.”

Keep **Clear conversation** separate from permanent memory deletion. Cancel pending writes and invalidate cached context when memories are deleted.

## 4. Performance and reliability

Memory extraction will yield to live conversation, turn detection and speech synthesis. Reuse the loaded Thinker to avoid loading a second copy.

| Metric | Phase 3.5 baseline | Phase 4 target |
|---|---:|---:|
| Idle memory | 27.5 GiB | Under 29 GiB |
| Median detector processing | 41 ms | Under 50 ms |
| Sustained speech generation | 2.18× | At least 2× |
| Additional ordinary reply latency | — | Under 50 ms median |
| Detector reference accuracy | 26/26 | 26/26 |

Explicit memory searches may take longer. If memory processing fails, Cadence will continue normal conversation and display a warning.

## 5. Validation and rollout

1. Create the rollback checkpoint `pre-phase-4`.
2. Implement storage, extraction, retrieval and management controls.
3. Verify cross-session recall after a full server restart.
4. Test corrections, conflicting information, deletion, interrupted replies and private-call isolation.
5. Verify that synthetic benchmarks cannot contaminate personal memory.
6. Repeat the 15-minute conversation benchmark with memory enabled and compare against Phase 3.5.
7. Update README and benchmark documentation.

**Default behavior** — Automatic memory is enabled for normal calls. Private mode is available before each call. Memories are retained until explicitly deleted. No cloud services or external API calls are used during calls.
