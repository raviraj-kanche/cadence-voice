# Cadence phase roadmap

Snapshot through Phase 6.7 · December 20, 2026

“Implemented” means the feature landed in Git. Live listening and performance goals are tracked separately. Original plans preserve the goals at the time. Reconstructions summarize the implementation using current repository paths. The first commit covers Phases 1 and 2 together.

| Phase | Status | Document |
|---|---|---|
| [1 · Full-duplex foundation](phase-1-full-duplex.md) | Implemented | Reconstruction |
| [2 · Voice and conversational improvements](phase-2-voice.md) | Implemented | Reconstruction |
| [3 · Memory footprint and playback](phase-3-playback.md) | Implemented | Reconstruction |
| [3.5 · MLX turn detection](phase-3.5-mlx-atd.md) | Implemented | Reconstruction |
| [4 · Persistent memory and personalization](phase-4-persistent-memory.md) | Implemented | Original plan |
| [5 · Native macOS app](phase-5-native-macos-app.md) | Implemented | Original plan |
| [6 · Conversational intelligence](phase-6-cadence-conversational%20intelligence.md) | Implemented | Original plan |
| [6.1 · Memory reliability](phase-6.1-memory-reliability.md) | Implemented | Reconstruction |
| [6.2 · Prevent repeated replies](phase-6.2-reply-guard.md) | Implemented | Reconstruction |
| [6.3 · Selective memory and review](phase-6.3-memory-review.md) | Implemented | Reconstruction |
| [6.4 · Shared encoding and streaming Thinker](phase-6.4-streaming.md) | Implemented | Reconstruction |
| [6.4.3 · Compare turn detectors](phase-6.4.3-detector-comparison.md) | Proposed | Proposal |
| [6.4.4 · Optimize S2-Pro streaming](phase-6.4.4-speech-streaming.md) | Proposed | Proposal |
| [6.4.5 · Conversation continuity testing](phase-6.4.5-continuity.md) | Proposed | Proposal |
| [6.5 · Conversational memory recall](phase-6.5-conversation-recall.md) | Implemented | Reconstruction |
| [6.6 · Competitive benchmarking and optimization](phase-6.6-competitive-benchmarking.md) | Partial · three engines tested | Plan and results |
| [6.7 · Conversation titles, continuity and repeat protection](phase-6.7-conversational-intelligence.md) | Implemented locally | Plan and results |

## Where to resume

Phase 6.5 shipped before 6.4.3–6.4.5. Start with **6.4.4** if sustained voice speed is the priority. Use **6.4.5** to check that interruptions preserve the story within a call. Use **6.4.3** to compare detector alternatives independently.

## Recorded baseline

The [Phase 6.5 replay](../../benchmarks/soak.json) completed 116 replies, 20 interruptions and 116 memory jobs in 30 minutes with zero failed memory jobs or simulated playback gaps. Peak worker memory was 31.0 GiB. Median detector time was 41 ms.

Median time from speech end to simulated playback was **1,092 ms**. Only **2 ms** elapsed after turn confirmation. Neither measurement includes physical speaker delay. Median synthesis reached **1.89×** against a 2.2× goal. The previous run measured 2.06× under a separate workload. The cause of the difference remains open.

## Reference and verification

- See the [project README](../../README.md) for startup and shutdown, the [Phase 6 guide](../phase-6.md) for call behavior and the [benchmark history](../BENCHMARK.md) for test conditions.
- Run commands from the repository root. Stop the regular server before running detector comparisons or standalone memory checks. Use temporary data for memory tests. Save existing benchmark outputs before running another replay because the JSON files can be overwritten.
- Check Warm’s humor, excitement and empathy with a listener. Simulated playback alone cannot establish voice quality or room echo cancellation.
