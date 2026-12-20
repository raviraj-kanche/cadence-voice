# Cadence vs. local speech-to-speech engines

December 20, 2026 · Apple M4 Max · 128 GB · macOS 15.6

## What we tested

One fixed 45-second caller track asks for seven times eight, the capital of France and a story about a penguin on a boat. At second 26 it says “Stop” and asks for two plus two. The final question asks which animal the caller requested. The four short-answer checks are 56, Paris, 4 and penguin. Review the engines’ text streams separately from the audio measurements. Text can differ from the speech a listener hears.

See [per-turn results](results.json) and the [phase plan](../../docs/plans/phase-6.6-competitive-benchmarking.md). The test uses a synthetic Samantha voice, an idle local server, private mode and a simulated output clock. No microphone or speakers are activated. The harness retains the synthetic caller under the ignored vendor directory. Generated speech is held in memory only.

## Results

Each latency is a **per-run median** from the end of caller speech to detected output activity. The timed count is per run. Memory shows the highest sample taken during each replay. The final column scores the four short answers from text, excluding the creative story.

| Engine and trial numbers | Timed turns | Median ms | Peak GiB | Correct per run |
|---|---:|---:|---:|---:|
| Cadence Natural before fix · 1 | 5/5 | 974 | 29.7 | 3/4 |
| Cadence Natural after fix · 2, 4 | 5/5 | 1,015 and 974 | 29.5 and 30.6 | 4/4 |
| Cadence Quick after fix · 3 | 5/5 | 972 | 30.8 | 4/4 |
| MLX-Audio Fish · 1, 2 | 5/5 | 1,377 and 1,357 | 44.84 and 44.82 | 4/4 |
| Moshiko Q4 · 1, 2 | 2/5 | 346 and 336 | 6.04 and 6.01 | 2/4 |

**Moshi’s two timed turns were both incorrect.** Both runs overlapped the caller on the first two questions and got those answers right. Neither produced detectable story audio before the interrupt prompt. The last two responses gave six and deer. A latency ranking across all three engines would be misleading.

Cadence interrupted the story about 609–615 ms after the interrupt clip started. MLX-Audio transitioned out of playback after 695–710 ms. Its simulated bridge reported one underrun per run. The two bridges count different events, so the figures cannot establish relative audible smoothness. The last run of each engine showed zero full-scale samples. Earlier runs did not collect that metric.

**Decision.** Retain Natural and the existing Fish stack. Cadence initially answered “dog” after the interruption. The corrected server keeps the caller’s request even when no complete phrase was heard. All three subsequent runs recalled the penguin. Quick had little advantage over the second Natural run. No Cadence run reached the 500 ms response target. Test the buffer and turn detector independently before adjusting defaults.

The measured stack used MLX 0.32.4 for Cadence, 0.33.0 for MLX-Audio and 0.26.5 for Moshi. These are small synthetic trials with repeated prompts, not estimates of general accuracy. Trial 1 for Cadence used the server before the fix. Repeating that baseline requires the prior server revision (16f5d1e) with the current benchmark client.

## Why the engines differ

- **Cadence** uses the existing live WebSocket server, Warm voice, streaming Thinker, 4-bit MLX turn detection and 4-bit synthesis. Its simulated client schedules packets immediately and acknowledges fully played phrases. Natural and Quick are call-scoped pause settings.
- **[Neywa Labs MLX-Audio](https://github.com/Neywa-Labs/mlx-audio/tree/8e8c75ce77aa8111c74b056a555ab516ea3519a3)** uses its FishSession, default 450 ms playback buffer and a simulated 10 ms device callback. We used Warm and the same source checkpoints. A temporary view transposes the split encoder’s convolution kernels for strict loading. This run loads the original detector and speech weights without Cadence’s runtime quantization. Differences in precision, scheduling, prompts and buffering prevent attributing a speed or memory difference to one optimization.
- **[Kyutai Moshi](https://github.com/kyutai-labs/moshi/tree/e6a55d2722a65870ef52a6c9f6ecfc0e90f38362/moshi_mlx)** uses Moshiko Q4, the local sampler defaults, a fixed seed and a synchronous Mimi codec. The adapter resamples the shared input to 24 kHz and processes 80 ms frames. Its continuous audio stream can respond before the caller finishes. There is no equivalent explicit flush signal.
- **[PersonaPlex MLX](https://github.com/Acelogic/personaplex-mlx/tree/71a4445ddeee219f8ebc0e38bfbb9f46d73dbb2b)** was audited only. The official [NVIDIA checkpoint](https://huggingface.co/nvidia/personaplex-7b-v1) returned HTTP 403. The client protocol was tested against a mock. After authorized setup, configure the upstream weight and voice paths for this machine, bind the server to loopback and use the optional command below.
- **[Fish’s reference implementation](https://github.com/fishaudio/fish-realtime/tree/main/realtime)** uses the same three model roles on another serving stack. Its duplex tests are a useful next workload. **[Hugging Face Speech-to-Speech](https://github.com/huggingface/speech-to-speech)** offers a modular pipeline for a future transcription-based control. Neither was timed here.

## Measurement rules

1. Caller speech ends at the last 16 kHz sample with absolute signed PCM value above 327 in each window. Detect output using two consecutive 20 ms blocks at or above −40 dBFS RMS. Count a block active at the caller boundary as overlap. Exclude overlaps and misses from latency and show their counts. Early sounds can include acknowledgments. Times are quantized to audio blocks.
2. Report wall-clock playback activity within the 45-second window. These timings exclude model loading, real speaker delay and acoustic echo cancellation. The long [soak test](../../docs/BENCHMARK.md) measures scheduling with a different method.
3. Sample macOS physical footprint roughly once per second during inference. Cadence sums three worker processes. Competitors measure the local inference process. The idle Cadence server remained resident during competitor runs and is excluded from their figures. Short peaks can be missed.
4. The interruption clock starts at the scheduled clip boundary, including any initial silence. Cadence records when queued samples are discarded. MLX-Audio records the transition out of playback during input processing. These are control events, not measured time to physical silence.
5. Full-scale sample counts are a check for potential saturation. They cannot establish intelligibility, naturalness or warmth. Compare randomized, level-matched replies with human listeners before rating those attributes. Use distinct prompts and voices before generalizing. The final recall probe is within the same call. Cross-call retrieval remains covered by the [memory tests](../../README.md).

## Reproduce

From the repository root, finish [Cadence setup](../../README.md) first. The additional setup uses uv, Python 3.12, Git and a public Moshi Q4 download of about 5 GiB. Keep sufficient free space for the environments and a temporary encoder copy. For the measured Fish checkpoint revisions see [setup.sh](../../setup.sh).

```bash
bash benchmarks/competitive/setup.sh
.venv/bin/python -m benchmarks.competitive.run prepare
```

Leave Cadence running and idle with all three models ready. Run one command at a time. Each result file uses the engine and trial number. Choose a fresh number to keep earlier runs.

```bash
export HF_HUB_OFFLINE=1
.venv/bin/python -m benchmarks.competitive.run cadence --trial 10
.venv/bin/python -m benchmarks.competitive.run cadence --trial 11 --pause Quick
vendor/competitive/moshi-env/bin/python -m benchmarks.competitive.run moshi --trial 10
vendor/competitive/fish-env/bin/python -m benchmarks.competitive.run neywa --trial 10
.venv/bin/python -m benchmarks.competitive.report vendor/competitive/*-10.json
```

For an authorized local PersonaPlex server exposing the upstream binary protocol on port 8000, run `.venv/bin/python -m benchmarks.competitive.run personaplex --trial 10`. The adapter leaves inference memory unknown because the server is a separate process.

To inspect the saved numbers without loading any model, run `.venv/bin/python -m benchmarks.competitive.report benchmarks/competitive/results.json`. Regenerating the caller on a different macOS release may change its hash. The report rejects mixed input hashes.
