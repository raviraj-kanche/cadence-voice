# Phase 6.4.5 — Conversation continuity testing

Proposed work. Targets below are acceptance criteria for a future experiment.

## Scope

Test continuity within one call. [Phase 6.5](phase-6.5-conversation-recall.md) covers recall between calls.

## Test sequence

Start with `.venv/bin/python apps/macos/Tests/story.py` against an idle running server. Extend that private-call scenario with repeatable assertions.

1. Ask for a story with a named character and a destination. Say “mm-hmm” during playback. The story should continue.
2. Interrupt with “What is the capital of France?” Check that old audio stops and the answer is Paris.
3. Say “continue”. Check the character, destination and last audible event. Fail if the story restarts, loops or assumes the listener heard cancelled text.
4. Repeat after enough turns to trigger context compression. End the private call and verify a fresh call has no private story details.

Record pass counts, false stops, interruption delay and playback gaps separately. Repeat on built-in speakers with echo cancellation for live acceptance. Keep microphone audio transient.
