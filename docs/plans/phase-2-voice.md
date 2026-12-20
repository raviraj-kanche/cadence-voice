# Phase 2 — Voice and conversational improvements

Reconstructed from `0dc30d1` together with Phase 1. The split by goal is retrospective. See the [benchmark history](../BENCHMARK.md) for recorded measurements.

## Goal

Make longer answers sound natural while keeping the assistant responsive to the caller.

## Design

Use `warm.wav` as the voice reference. Preserve its identity and American pronunciation while varying phrasing, pauses and expression. Distinguish short acknowledgments from a change of topic. Keep temporary listening cues out of conversation history.

## Verify

Run `node tests/test_mic.cjs` for browser audio handling. Listen to several sentences, say “mm-hmm”, then interrupt with a full question. Check for clipped words, feedback, false stops and unwanted voice changes. [Phase 6](../phase-6.md) describes the later interruption policy.
