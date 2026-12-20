# Phase 6 conversation guide

The native app sends optional preferences when a call starts. Both clients use the same confirmed-turn detector. Existing clients can omit all three fields.

| Field | Default | Other values |
|---|---|---|
| `pause` | Natural | Quick, Patient |
| `expression` | Expressive | Subtle, Steady |
| `extended` | true | false |

## During a call

The detector works in 320 ms frames. Quick, Natural and Patient add zero, one and three frames respectively to the detector’s end-of-turn confirmation rule. Drafting can begin early. Resuming speech cancels the draft. Brief overlap leaves playback intact until Fish signals a new turn. Stop Reply clears playback immediately.

The Thinker can change delivery twice after the opening cue. S2-Pro receives a delivery prompt and the selected reference. The default remains `warm.wav`. Mood cues are temporary. Extraction instructions and text filters discourage storing inferred emotions. As with other model output, review saved facts for mistakes.

Extended context keeps the latest exchanges that fit an estimated 3,072-token history budget, up to twelve. The current request is separate. The Thinker updates a short rolling brief in idle time. It can lag or omit details under load. Turning Extended context off limits history to five exchanges without a brief. Only completed assistant phrases acknowledged by the player count toward story progress. Clear and hangup discard the temporary context, including in private calls.

## Reducing first reply latency

When Fish recognizes a new turn, the Thinker prepares the history while the caller speaks. This pass produces no text, saves no memory and leaves earlier exchanges intact. At drafting time it reuses the prepared state once, only if the turn, token prefix and earlier audio features still match. Otherwise it processes the full prompt. Clear, hangup and memory invalidation reset this state.

S2-Pro sends six codec frames initially, followed by another six. Packet sizes grow as playback gains a buffer. The voice reference, turn confirmation rules and 12-turn context limit stay the same. Existing installations can apply the streaming change offline with `python3 scripts/patch_speech.py` from the project root and a server restart. Fresh installations run it during setup.

The replay measures confirmation to a simulated player’s acknowledgment. If audio is already waiting at confirmation, this measures mostly the local message round trip. It excludes the pause at the end of speech, device scheduling and time until a listener hears the first word.

## After a call

Open Memory to compare up to 50 suggested pairs at a time. The review list uses stored MiniLM vectors. Similarity can be high for opposite preferences. Check the meaning before merging. The editor starts with the newer text and keeps its topic. A merge checks both revisions, embeds the replacement and removes the second fact in one transaction. Keep Both and Dismiss leave both facts intact. Changing either fact makes the pair eligible again. Turn off Memory suggestions in Settings to skip loading the list.

The authenticated local `POST /memory` endpoint accepts `review` to list pairs and `keep`, `dismiss` or `merge` with a returned `pair`. Merge also needs `text`. End the call before editing. Private calls block memory access.

## Rollback and privacy

The source checkpoint is `pre-phase-6`. Before upgrading an existing database, Cadence makes a private SQLite backup under `~/Library/Application Support/Cadence/`. The backup includes pre-upgrade notes and is never searched. Later edits and deletions only affect the active database. Delete the backup separately when finished with rollback.

To roll back, quit Cadence and stop any separate server. Preserve the current database and its sidecar files together before restoring the pre-upgrade copy as `memory.sqlite3`. A restore loses subsequent edits and can bring back deleted notes. Rebuild the tagged version in a separate checkout and run its install script.

## Live acceptance

With the built-in speakers and microphone and echo cancellation enabled, ask for a complete story. Try a brief “mm-hmm”, a cough and a laugh. Then interrupt with a question and ask to continue. Check continuity, intelligibility and whether the voice stays recognizable across a joke, good news and a request for comfort. Compare the results with [the automated measurements](BENCHMARK.md). A playback acknowledgment measures software timing. It cannot measure when sound in the room stops.
