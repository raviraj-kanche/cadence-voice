# Phase 1 — Full-duplex foundation

Reconstructed from `0dc30d1`, the first joint snapshot of Phases 1 and 2. See the [benchmark history](../BENCHMARK.md) for recorded measurements.

## Goal

Run a conversation locally on the Mac while the microphone stays open during playback. Use the browser’s echo cancellation with the built-in speakers and microphone.

## Design

- Send 16 kHz caller audio to the local server in 320 ms frames. Fish Realtime1-Mini ATD tracks turn boundaries.
- Let the 4-bit MLX Thinker hear audio directly. Stream its text into 4-bit MLX Fish S2-Pro for 44.1 kHz speech.
- Keep the three workers independent. Hold speculative replies until the turn is confirmed and discard stale work after cancellation.

## Verify

Follow the [startup guide](../../README.md). Start a call, ask for a story and interrupt with a question. Check that the old audio stops, the new answer plays and no old packets return. Repeat after mute and hangup. Test echo in a room separately from simulated playback.
