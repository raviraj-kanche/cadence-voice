# Phase 6 — Cadence Conversational Intelligence

## 1. Summary

Make Cadence feel more natural, expressive and attentive during everyday conversations while preserving its existing full-duplex architecture.

Keep all three Fish models, the Warm voice, MLX acceleration, native macOS app and completely local processing.

Create a rollback checkpoint named `pre-phase-6` before implementation.

## 2. Conversation and voice improvements

| Feature | Phase 6 behavior |
|---|---|
| Natural pauses | Allow thinking pauses without prematurely answering. |
| Interruptions | Continue speaking through brief sounds and stop when Fish confirms a new user turn. |
| Emotional expression | Make humor, excitement, empathy and curiosity noticeably more expressive. |
| Voice consistency | Preserve the Warm voice, American accent, breathiness and characteristic texture. |
| Storytelling | Maintain narrative continuity across interruptions and follow-up questions. |
| Conversational context | Remember more of the current conversation without excessive memory growth. |
| Response speed | Reduce unnecessary delays while preserving speech quality. |

### Turn-taking and interruptions

- Preserve speculative response generation while waiting for turn confirmation.
- Apply confirmed-interruption behavior consistently across the native app and browser.
- Ignore isolated background speech predictions, short acknowledgments and accidental microphone activity.
- Cancel queued speech immediately when a genuine new turn is confirmed.
- Keep the manual Stop Reply button instantaneous.
- Add configurable pause sensitivity with Natural, Patient and Quick presets. Default to Natural.

### Emotional voice delivery

Use the existing Thinker to select expressive delivery cues from speech, conversational context and the meaning of the response.

| Conversation | Voice delivery |
|---|---|
| Casual conversation | Warm, relaxed and familiar |
| Humor | Playful, smiling and lightly amused |
| Excitement | Energetic with greater pitch variation |
| Emotional conversation | Softer, slower and more empathetic |
| Curiosity | Engaged and inquisitive |
| Storytelling | Expressive pacing with natural dramatic pauses |
| Technical explanations | Clear, measured and articulate |

- Use supported S2-Pro delivery prompts and existing voice conditioning.
- Maintain consistent delivery across sentence boundaries.
- Allow controlled emotional transitions within longer replies.
- Avoid repetitive breathing sounds, exaggerated reactions and spoken stage directions.
- Preserve `warm.wav` as the default reference.
- Treat emotional interpretation as a conversational inference. Never persist inferred emotional states.

### Long-form conversations

- Expand live context from five to a maximum of twelve completed turns, subject to an input-token budget.
- Retain recent turns verbatim and compact older context into an ephemeral rolling summary using the existing Thinker.
- Prioritize the current request and most recent conversation when approaching the context limit.
- Track narrative progress using only speech confirmed as played.
- Resume interrupted stories from the last completed phrase.
- Clear temporary context on hangup or Clear, including private calls.

## 3. Intelligent memory

Improve the existing SQLite and MiniLM memory system.

- Automatically consolidate exact duplicate facts using normalized subject and text.
- Preserve the newest confirmed correction when a preference changes.
- Use semantic similarity to identify potentially related facts. Initially flag pairs with cosine similarity of at least 0.88 and different normalized text.
- Present possible duplicates for manual review. Never automatically combine ambiguous or contradictory facts.
- Keep separate call summaries intact, even when conversations cover similar subjects.
- Prevent deleted facts from reappearing through cached context or background jobs.
- Preserve existing sensitivity filtering, private-call isolation and memory failure recovery.

### Native Memory interface

Add a **Review Suggestions** section containing:

- Existing memory and suggested match
- Keep Both
- Merge and edit
- Dismiss suggestion

Require explicit confirmation before replacing saved information. Store dismissed pairs locally and invalidate them when either entry changes.

Extend the authenticated memory API with review, merge and dismiss operations. Perform merges transactionally and refresh embeddings after changes. Back up the existing database locally before migration.

## 4. Native app and performance

Add a **Conversation** section in Settings.

| Setting | Default |
|---|---|
| Emotional expression | Expressive |
| Pause sensitivity | Natural |
| Interruption behavior | Confirmed speech |
| Conversational context | Extended |
| Memory suggestions | Enabled |
| Voice | Warm |

Extend the existing call configuration with optional conversation preferences. Older clients retain compatible defaults.

Add performance diagnostics to the Models screen for response latency, confirmed interruptions, canceled drafts and current context usage. Keep diagnostics free of conversation content.

### Performance targets

| Metric | Phase 5 baseline | Phase 6 target |
|---|---:|---:|
| Idle model memory | 27.6 GiB | Under 29 GiB |
| Peak model memory | 31.7 GiB | Under 34 GiB |
| Median turn detection | 40 ms | Under 50 ms |
| Median confirmed turn to playback | 264.5 ms | Under 250 ms |
| Sustained speech synthesis | 2.19× | At least 2.2× |
| Confirmed interruption to playback cancellation | Measure separately | Under 100 ms |
| Native app memory | 68.8 MiB | Under 250 MiB |

Measure caller speech onset to interruption separately, since waiting for confirmation introduces additional latency. Prioritize avoiding false interruptions if these targets conflict.

## 5. Testing and delivery

### Automated verification

- Existing Python, Swift and browser regression tests.
- Detector reference fixtures and interruption replay.
- Pauses, coughing, laughter, acknowledgments and genuine interruptions.
- Multi-sentence playback and voice continuity.
- Story interruption, continuation and context retention beyond five turns.
- Duplicate detection, correction, merge, dismissal and deletion.
- Private calls with zero persistent memory access.
- Thirty-minute synthetic conversation benchmark with temporary memory.
- Native launch, window closing, quitting and model unloading.

### Live acceptance

Verify on the MacBook Pro's built-in microphone and speakers:

- Cadence finishes a complete story without unintended cancellation.
- Saying “mm-hmm” does not end the story.
- Asking a new question interrupts playback.
- Saying “continue” resumes the narrative coherently.
- Humor, excitement and empathy sound noticeably different while retaining the same voice identity.
- Extended conversations remain intelligible without choppy playback or increasing memory pressure.

### Delivery

1. Create `pre-phase-6` rollback checkpoint.
2. Implement conversation handling and expressive delivery.
3. Implement extended context and intelligent memory.
4. Integrate native settings and diagnostics.
5. Run automated and live acceptance tests.
6. Install the updated Cadence app.
7. Update README, benchmarks and Phase 6 documentation.
8. Create `phase-6-stable` after acceptance. Leave GitHub publishing for explicit approval.

**Constraints:** No additional large models, cloud APIs, external speech services, persistent audio recordings or changes to the existing voice identity. Web search and Mac automation remain separate future phases.
