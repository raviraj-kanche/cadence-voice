# Phase 6.6 — Competitive benchmarking and optimization

## Decision

Keep Cadence’s current three Fish workers, Warm reference and Natural pause default. Compare engines on the same Mac before changing the serving stack. The first benchmark identified a turn-history bug and led to a targeted fix. See the [comparison and reproduction guide](../../benchmarks/competitive/README.md).

## Scope and evidence

- Compare Cadence with Neywa Labs MLX-Audio using local Fish weights and with Kyutai Moshiko Q4 using Mimi. Record time to output, overlap, misses, interruption behavior, same-call recall and physical footprint. Keep an explicit denominator for each metric.
- Use a fixed synthetic caller, separate Python environments and private calls. Keep the third-party code, weights, prompts in audio form and working logs out of Git. Preserve aggregate results and per-turn numeric data.
- Include one open-ended story, three short questions and a follow-up about the interrupted request. Review text correctness separately from waveform activity.
- Exercise both the existing Natural and Quick settings. Never make early overlap look like zero latency.

## Implemented correction

Before the first complete phrase, a new turn could cancel playback before any history entry existed. Preserve the prior confirmed caller turn in the current call with an empty assistant response when playback had begun. Keep completed phrases if already acknowledged. Continue to exclude forgotten content, cancelled drafts and stale playback acknowledgments. Clear still resets the call.

## Remaining acceptance

1. Run PersonaPlex after the owner obtains NVIDIA weight access. Its protocol adapter requires a local server.
2. Compare voice naturalness with blinded human ratings on matched sentences. Check real-room echo, interruptions and speaker timing separately.
3. Repeat on varied speakers and longer workloads. Isolate buffer and precision effects before drawing architecture-level conclusions. The proposed [detector comparison](phase-6.4.3-detector-comparison.md), [synthesis optimization](phase-6.4.4-speech-streaming.md) and [continuity suite](phase-6.4.5-continuity.md) remain separate.
