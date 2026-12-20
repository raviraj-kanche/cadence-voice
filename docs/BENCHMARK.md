# Fish Realtime1-Mini on Apple M4 Max

Tested December 14–17, 2026 on a 128 GB MacBook Pro running macOS 15.6. The server used local weights, with Hugging Face and Transformers offline mode enabled. Thinker and S2-Pro ran in MLX 4-bit. Phase 3 used PyTorch MPS BF16 for turn detection. The detector gets priority during concurrent generation.

## Phase 6.6 competitive replay · December 20, 2026

See the [same-Mac comparison](../benchmarks/competitive/README.md) and [numeric results](../benchmarks/competitive/results.json). This short test uses a waveform threshold on simulated output. Keep it separate from the longer scheduling benchmarks below.

## Phase 6.5 conversation recall · December 19, 2026

The [30-minute replay](../benchmarks/soak.json) used temporary memory and simulated playback. All 5,624 detector ticks arrived. Cadence completed 116 replies, 20 interruptions and 116 memory jobs with no memory failures, playback underruns or queued detector frames. Both Phase 6.4 optimizations were enabled. All 116 encodings were reused. There were no streaming fallbacks.

| Metric | Result |
|---|---:|
| Peak worker memory | 31.0 GiB |
| Median detector time | 41 ms |
| Median speech end to simulated playback | 1,092 ms |
| 95th percentile speech end to simulated playback | 1,175 ms |
| Median confirmation to simulated playback | 2 ms |
| Median synthesis | 1.89× |

Synthesis was slower than the 2.06× Phase 6.4 run. These separate replays do not isolate the cause. The Phase 6.5 acceptance criteria were no failed memory jobs, no playback gaps and peak worker memory below 34 GiB.

Separate spoken tests used seeded temporary summaries and checked the latest saved discussion, two saved calls ago, yesterday and a topic-specific date question. Storage tests covered the full 480-character limit, calendar boundaries, the active call, archived entries, deletion and context preservation. A subsequent singular/plural keyword adjustment was checked separately with unit tests and read-only retrieval. The voice tests exercise selected prompts. Recognition and tool selection may still vary with phrasing.

## Phase 6.4 · December 19, 2026

### Final 30-minute replay

The Phase 6.4 replay ran with both flags enabled after the block-boundary fix. It completed 116 replies and 22 interruptions. All 5,624 frames returned detector ticks without a backlog or scheduling gaps. A separate simulated private call continued an interrupted story for eight phrases.

| Measurement | Result | Goal |
|---|---:|---:|
| Worker memory, idle / peak | 27.5 / 31.1 GiB | <29 / <34 GiB |
| Feature reuse | 116/116 | ≥95% |
| Streamed blocks / fallbacks / resets | 232 / 0 / 0 | |
| Median detector time (p95 96 ms) | 43 ms | <50 ms |
| Median confirmation to simulated playback (p95 62 ms) | 2 ms | <250 ms |
| Median speech end to simulated playback (p95 1,186 ms) | 1,093 ms | |
| Median synthesis | **2.06×** | ≥2.2× |
| Memory failures / playback underruns | 0 / 0 | 0 / 0 |

Synthesis missed the release target. Both optimizations were enabled by default after the user tested them and accepted the synthesis tradeoff. The Mac reported battery power before the short comparisons and AC power during the long replay. Treat the long replay as an acceptance check. Power, generated wording and device load can affect throughput.

### Isolated Thinker

`check_streaming.py` used the same synthetic inputs and sampling seed on the 4-bit model in all four configurations. Each cell is one observation of milliseconds from submitting the final input to the first generated token. Streaming processed complete blocks in advance. The first configuration also paid cold shape costs. The 1-second input had no complete streaming block.

| Configuration | 1 s | 5 s | 10 s | 20 s | 45 s | Median for 10–45 s |
|---|---:|---:|---:|---:|---:|---:|
| Original | 139 | 193 | 181 | 299 | 523 | 299 |
| Shared | 60 | 132 | 181 | 275 | 505 | 275 |
| Streaming | 61 | 55 | 54 | 56 | 57 | 56 |
| Both | 60 | 54 | 54 | 56 | 59 | 56 |

All 20 answers passed the arithmetic or capital-city check. The smallest cosine similarity between streamed and original features was 0.99583. The median long-input processing time fell by 80% comparing shared alone with both. Incremental execution shifts work earlier and incurs overhead. Cumulative encoder time over these five clips rose from 237 ms with sharing alone to 910 ms with both. This metric excludes language generation and synthesizing replies.

### Short voice comparisons

Four temporary servers replayed the same five prompts over 78 seconds each. All completed without memory failures or playback gaps. Each shared run reused 5/5 audio encodings. Each streaming run initially fell back once at a block boundary. The finalizer was subsequently updated to drain a complete last block before the partial tail.

| Configuration | Median speech end to simulated playback | Median detector | Median synthesis |
|---|---:|---:|---:|
| Original | 1,099 ms | 42 ms | 2.17× |
| Shared | 1,100 ms | 43 ms | 2.13× |
| Streaming | 1,090 ms | 43 ms | 2.12× |
| Both | 1,100 ms | 43 ms | 2.07× |

Speech end uses the final synthetic sample above 1% amplitude on the microphone timeline. Playback starts at the first audio packet received by the simulated client. This includes packetization and the pause for turn confirmation. Speaker and device latency are excluded. The short runs show little difference in this measure and do not establish a synthesis speedup.

## Phase 6.3 memory policy · December 19, 2026

The Phase 6.3 replay used disposable memory, synthetic speech and simulated playback. All 5,624 frames returned detector ticks. The run produced 116 replies with 21 interruptions, no scheduling gaps, no queued detector frames, no playback underruns and no failures in 116 memory jobs.

| Metric | Observed | Goal |
|---|---:|---:|
| Idle workers | 27.6 GiB | <29 GiB |
| Peak workers | 31.6 GiB | <34 GiB |
| Median detection (p95 98 ms) | **57 ms** | <50 ms |
| Median confirmation to simulated playback (p95 181 ms) | 2 ms | <250 ms |
| Median synthesis | **2.10×** | ≥2.20× |

Two performance targets remain open. The Mac reported battery power after the run. This does not establish the cause of the difference. Confirmation-to-playback timing excludes the wait for turn confirmation and physical speaker latency. Voice regressions on separate temporary databases covered restart, an unchanged mention count after lookup, private calls, correction review, forgetting, older preferences and early hangup.

## Phase 6 latency update · December 18, 2026

The December 18 repeat replay used the same five synthetic questions and 30-minute schedule, temporary memory, Natural pauses, Expressive delivery and the Warm reference. All 5,624 frames returned results. There were 116 replies, 23 interruptions, 116 memory jobs, zero memory failures, zero scheduling gaps and zero simulated playback underruns. Context reached 12 exchanges and 99 replies reported a rolling brief.

| Metric | Initial Phase 6 | Updated |
|---|---:|---:|
| Median confirmation to simulated playback | 593 ms | 2 ms |
| 95th percentile confirmation to simulated playback | Unmeasured | 237 ms |
| Median detector time | 40 ms | 40 ms |
| 95th percentile detector time | 51 ms | 84 ms |
| Maximum queued detector frames | 0 | 0 |
| Median synthesis speed | 2.21× | 2.20× |
| Peak worker memory | 31.1 GiB | 31.4 GiB |

The Thinker now prepares earlier exchanges while the caller speaks. S2-Pro releases the first six codec frames together, down from sixteen. Cadence still waits for confirmed turn end before releasing audio. The median reflects how quickly the simulated client acknowledges audio that is often ready at confirmation. It excludes the time from the last spoken word until confirmation and physical speaker latency. The detector’s slower tail stayed below the 320 ms frame duration at the 95th percentile. Real calls can vary with prompt length, memory searches and interruptions.

## Initial Phase 6 · December 18, 2026

The 30-minute replay at commit `125be55` used synthetic caller audio, simulated playback and temporary memory. All 5,624 frames returned detector results. The replay completed 116 replies, 23 interruptions and 116 memory jobs, with zero memory failures, scheduling gaps or queued frames. Recent context reached 12 exchanges. The Thinker reported an earlier brief on 99 replies. Two previous runs ended when the detector backlog exceeded three seconds. The first coincided with host sleep. The final run used `caffeinate -di .venv/bin/python -m benchmarks.soak`. The harness now reports scheduler stalls over one second and pauses its synthetic clock across them.

| Measurement | Observed | Goal |
|---|---:|---:|
| Idle workers in [short replay](../benchmarks/benchmark.json) | 27.6 GiB | <29 GiB |
| Peak workers in long replay | 31.1 GiB | <34 GiB |
| Median detector time | 40 ms (p95 51 ms) | <50 ms median |
| Median confirmed turn to simulated playback | **593 ms** | <250 ms |
| Median synthesis | 2.21× | ≥2.2× |
| Confirmed interruption to simulated flush acknowledgment | 1 ms median, 1 ms max | <100 ms |
| Native app after normal relaunch | 58.2 MiB | <250 MiB |

First playback missed the target and was slower than Phase 5. The run changed multiple factors including context length and expressive prompts. It does not isolate a single cause. Worker totals exclude the server, MiniLM and native app. The native process measured 344.9 MiB immediately after the hardware diagnostic, above the app goal. Normal idle memory was measured separately after relaunch.

The short replay matched all 26 reference decisions, canceled playback 673 ms after simulated caller onset and replied “56.” The private dragon story replay interrupted after 964 ms and completed nine continuation phrases totaling 166 words. These onset times include waiting for Fish to recognize speech. The flush measurement starts after confirmation and ends at a software acknowledgment. Neither measures the instant the speakers go quiet. The default detector ignored the recorded “mm-hmm”, a shaped noise burst and two synthesized laugh-like pulses. Real coughs, laughter, story coherence and perceived expressiveness still require live assessment.

The installed build played all 12 Warm packets in 8.124 seconds on built-in devices at 96 kHz with voice processing enabled. It discarded 27 microphone packets and detected zero onsets. Quitting stopped the server and workers. Reopening automatically loaded all three at 27.3 GiB idle. The migrated database passed SQLite quick_check at schema version 6, with an owner-only backup.

## December 18 native playback check

The revised native player converted ten packets, including a 512-sample sentence tail, to the same output as a single buffer. Maximum sample difference was zero at 44.1, 48 and 96 kHz. The installed app played all 12 packets of the 8.081-second Warm reference through the built-in speakers in 8.121 seconds, with voice processing active at 96 kHz mono. It discarded 27 microphone packets. No render errors appeared during the test. This measures completion timing and conversion continuity. It cannot establish subjective intelligibility in a live call.

## Phase 5 native macOS client

The Phase 5 15-minute replay used the Python WebSocket client, synthetic speech, simulated playback and a temporary database. All 2,812 frames returned detector results. The run completed 58 replies, 11 interruptions and 58 memory jobs with zero failures. The maximum queue was zero. Median detection was 40 ms (p95 48.35 ms), median confirmation to simulated playback was 264.5 ms and median synthesis was 2.19×. Combined physical footprint for the three workers peaked at 31.7 GiB. This excludes the server, MiniLM and the Mac app.

The Phase 5 short replay matched all 26 detector decisions and answered “Fifty-six” after the interruption. Playback cancellation took 370 ms in the simulation. The short response synthesized at 1.92×, below the 2× target. Worker footprint measured 27.6 GiB idle and 30.3 GiB peak.

The authenticated Swift WebSocket check sent a synthetic question, confirmed the Warm configuration and received “56” with 102,400 bytes of PCM. The server rejected an invalid key and refused shutdown mid-call, then unloaded when idle. The installed release app connected to the normal server on port 8765 and measured 68.8 MiB of idle physical footprint. The three workers measured 27.3 GiB at that point.

The Swift audio check processed 30 minutes of generated 48 kHz mono audio, including mute, onset detection and reset. It produced 5,624 complete packets before reset. A separate accelerated AVAudioEngine render completed 79,380,000 samples at 44.1 kHz. These tests run offline. The installed app also passed a brief hardware check on the built-in MacBook Pro microphone and speakers. With voice processing enabled and both client buses at the aggregate device rate of 96 kHz mono, eight microphone packets arrived and silent playback completed. Forcing 48 kHz on this setup had caused a render error. Acoustic echo suppression with audible speech, physical playback latency, thermal behavior during a live call and sustained animation frame rate still need on-device assessment.

## Phase 4 local memory

All December 17 tests used synthetic speech and temporary local databases. The three-worker footprint measures ATD, Thinker and S2-Pro. It excludes the Python server, MiniLM inside that server, the browser and other system memory.

### Recall and privacy

`.venv/bin/python -m scripts.check_memory --timings` saved a black coffee preference, restarted the entire server with the same temporary database and recalled the preference on the first turn. Two private calls did not change the saved records. A normal call replaced the preference with oat milk. A spoken request removed the fact. `.venv/bin/python -m scripts.check_memory --search` verified retrieval of a cinnamon preference after six newer facts pushed it out of the starting context. These cases exercise real model inference on macOS Samantha audio. They do not guarantee recognition of every phrasing or detection of all sensitive information.

### Ordinary reply timing

Each question ran in a new call with memory enabled and in a private call, alternating which mode ran first. The client measured milliseconds between receiving turn confirmation and the first audio packet. Eager drafting can do most of the work before turn confirmation. These times exclude turn detection and physical playback.

| Question | Memory on | Private |
| --- | ---: | ---: |
| Capital of Japan | 5 | 42 |
| Seven times eight | 2 | 5 |
| Color of grass | 2 | 155 |
| Planet with rings | 121 | 154 |
| Largest ocean | 122 | 77 |

The median paired difference was −33 ms. These five pairs met the target of less than 50 ms added median latency. Response length, wording and eager drafting varied, so the sample cannot establish a speedup. The fixed instruction prefix is cached from a synthetic prompt at startup. Search results and caller content are excluded from this reusable cache. Explicit searches can take an additional inference pass.

### Short replay

The Phase 4 short replay matched 26/26 official detector decisions. It completed two memory jobs and answered “Fifty-six” after an interruption. Median detector time was 39.5 ms and p95 was 43 ms. The flush took 365 ms, 10 ms longer than the previous short run. The short answer synthesized at 1.95×. Idle workers measured 27.6 GiB and their sampled peak was 30.3 GiB.

### Sustained replay

The Phase 4 900-second replay completed all 58 memory jobs with zero failures and none pending after disconnect. The isolated test server shut down and the temporary database was discarded. Both runs used the same synthetic conversation schedule. These are single runs and do not isolate every cause of timing changes.

| Metric | Phase 3.5 | Phase 4 |
| --- | ---: | ---: |
| Detector frames returned | 2,812 / 2,812 | 2,812 / 2,812 |
| Replies / interruptions | 58 / 11 | 58 / 11 |
| Detector median / p95 | 41 / 55 ms | 41 / 48 ms |
| Peak / final queue | 1 / 0 | 0 / 0 |
| Median turn confirmation to simulated playback | 368.5 ms | 266.5 ms |
| Median synthesis speed | 2.18× | 2.20× |
| Peak worker footprint | 30.7 GiB | 31.0 GiB |

## Phase 3.5 detector comparison

On December 16, each backend ran separately on the same Mac with the same audio. The isolated test measures the detector alone. The three-worker replay interrupts a story and asks for seven times eight. Each configuration matched all 26 decoded fixture tokens, canceled the story during playback, answered “Fifty-six” and had zero queued detector frames at the sampled ticks.

| ATD | Isolated median | Three-worker median / p95 | Idle / peak GiB | Interrupt to flush | Synthesis |
| --- | ---: | ---: | ---: | ---: | ---: |
| PyTorch MPS BF16 | 63.6 ms | 109 / 124 ms | 33.8¹ / 35.8 | 388 ms | 1.76× |
| MLX BF16 | 35.2 ms | 43 / 57 ms | 32.4 / 34.1 | 359 ms | 1.91× |
| MLX 8-bit | 33.4 ms | 41.5 / 62 ms | 29.2 / 32.1 | 367 ms | 1.99× |
| MLX 4-bit | 32.5 ms | 41 / 54 ms | 27.5 / 29.8 | 355 ms | 2.01× |

¹ PyTorch idle memory is the preceding Phase 3 measurement. All other measurements in the table are from December 16. Memory is the sum of macOS physical footprints for the three workers. The short checks sample memory after loading and during replay. Startup conversion can temporarily use more memory.

These are single trials. The small timing differences between MLX variants may be noise. MLX 4-bit used the least memory. Its 355 ms cancellation missed the sub-350 ms target. The replay aligns speech onset with the start of a 320 ms frame and measures delivery of a software flush. First-frame alignment, real acoustics and speaker buffering affect what someone hears. Synthesis speed here covers one short answer.

### Detector behavior

Run `.venv/bin/python -m scripts.check_atd mlx-4bit` with the server stopped. Repeat with `mlx-8bit` and `mlx-bf16`, then run `.atd/bin/python -m scripts.check_atd torch`. These tests use the official sample, silence, playback overlap, the local acknowledgment clip and forced quiet and hard context resets. A fixture match measures decoded decisions on this sample only. Raw logits can differ across backends.

All four configurations detected a new speaker during playback and preserved the chunk counter across both context resets. Directly injecting `voices/mm-hmm.wav` as caller audio during playback exposed an existing false interruption. Cadence's fast interruption rule fired on the first speech frame. Fish classified the next frame as a backchannel. No new user turn opened. The check reports this warning separately and rejects an unexpected turn start. The test bypasses the microphone and browser echo cancellation.

### MLX 4-bit sustained replay and browser check

The December 16 WebSocket replay returned 2,812 detector results for 2,812 frames. It produced 58 replies and counted 11 flushes during simulated playback. Detector time was 41 ms median and 55 ms p95. The queue reached one frame and ended empty. Median synthesis was 2.18×. Median confirmed turn end to simulated playback was 368.5 ms, compared with 339 ms in the older December 14 run. Detector improvement alone does not establish a faster end-to-end reply.

Worker footprint peaked at 30.7 GiB and returned to 27.3 GiB after the replay. Swap showed 44.38 MB at the start, midpoint and end. macOS reported normal pressure at the midpoint and end. The 4-bit option became the default based on fixture parity, memory and sustained throughput. The original fallback remains available via `./start.sh --atd-backend torch`.

A muted Chrome call using prerecorded input returned “The capital city of Japan is Tokyo.” Chrome reported echo cancellation enabled on its fake input, 62 ms from confirmed turn end to scheduled playback and 2.14× synthesis. Mute, stop, clear and hangup returned the page to ready. This check cannot verify physical echo suppression or speaker latency.

## Phase 3 memory and playback

### Single server after restart

| Worker footprint | Before restart | After restart, idle |
| --- | ---: | ---: |
| ATD | 26.3 GiB | 9.8 GiB |
| Thinker | 19.7 GiB | 19.7 GiB |
| S2-Pro | 4.3 GiB | 4.3 GiB |
| Total | 50.3 GiB | 33.8 GiB |

In one muted Chrome replay using prerecorded speech, the three workers peaked at 35.7 GiB and settled at 34.0 GiB after the call. macOS reported normal memory pressure throughout sampling. Swap usage was 44.38 MB before and after. The browser reported 154 ms from confirmed turn end to scheduling audio and 1.93× speech synthesis speed. These are single-call observations.

### Detector and decoder checks

The detector now loads BF16 weights before moving them to Metal. The previous path first moved FP32 weights to Metal. Three isolated detector passes each reproduced 26 of 26 fixture decisions at about 10 GiB of physical footprint. The original live detector used 26.5 GiB.

The December 15 three-worker replay peaked at 36.4 GiB, down from 52.2 GiB. Turn detection matched 26 of 26 decisions. The first two turn-to-audio times were 1,588 ms and 231 ms, with a 404 ms interruption and 1.61× synthesis on the completed answer. Another server was running an open call on the same GPU. These timings do not establish an end-to-end speedup.

Run `.venv/bin/python -m scripts.check_decoder` to compare the previous full-prefix decoder with the new implementation. For 245 synthetic codec frames, the repeated trial took 2.503 seconds for full decoding and 0.616 seconds for the optimized decoder. The peak absolute difference was about 0.0000006 on normalized samples. These times exclude text generation and speech token generation. With rasp enabled, the filter still uses the full waveform to preserve continuity.

An experimental 10-frame first packet exposed a playback gap under concurrent load. A separate 90-second replay of that experimental configuration produced six replies and one interruption at a median 1.16× synthesis speed. The application retains the previous 16-frame first packet. A dedicated long run with the final configuration is still needed.

## December 15 conversation update

The earlier short replay matched 26 of 26 detector decisions. The server sent the stop command 389 ms after simulated speech onset and answered “Fifty-six.” The peak worker footprint was 52.2 GiB and synthesis ran at 1.67× playback speed. The 395 ms result below is an earlier single trial. The difference is too small to establish a speedup.

A separate muted Chrome test with simulated server messages and prerecorded input exercised the temporary volume dip, recovery, and listening clip. Only the full reply appeared in conversation history. The offline replay does not measure browser volume changes.

## December 14 results

- The original FP32 detector fell over three seconds behind during concurrent synthesis. With BF16, shorter computation chunks and GPU priority, all 26 official fixture decisions matched. In a synthetic interruption test the server issued a flush 395 ms after the simulated caller started speaking. The new answer to seven times eight was “Fifty-six.” The short answer synthesized at 1.77× playback speed. The combined worker physical footprint peaked at 52.1 GiB during this replay.
- Before cache limits were added, the 900-second WebSocket replay sent 2,812 audio frames and received 2,812 detector results, with 58 replies and 13 interruptions during simulated playback. Median detector time was 108 ms and p95 was 194 ms per 320 ms frame. Peak pending audio reached six frames (1.92 seconds), ending at zero. Median synthesis speed was 1.35× playback speed. The original 27.8 GB RSS result severely understated memory use. Activity Monitor subsequently showed 91.23 GB for S2-Pro alone. The dashboard and both test scripts now use the macOS physical footprint for each worker. See [soak.json](../benchmarks/soak.json).
- Median time from confirmed end of turn to simulated playback was 339 ms. This excludes turn detection and physical speaker delay. A Chrome test with prerecorded speech through the microphone worklet returned “The capital city of Japan is Tokyo.” Chrome reported 530 ms from confirmed turn end to scheduling playback and 1.32× synthesis speed. Playback completion, mute, stop, clear and hangup were exercised with muted test hardware.
- Live built-in microphone and speaker echo suppression, acknowledgment handling in a real room, audible playback quality, and physical time to silence after a flush require a live call. The short interruption measurement is a single trial.

## Reproduction

Run `./setup.sh` on a fresh installation with uv, hf, Git, Python 3 and FFmpeg. It downloads about 42 GB of checkpoints and runs the offline check. Use `./start.sh --check` to repeat the short test with the server stopped. Start with `./start.sh --test-memory --no-browser`, then run `.venv/bin/python -m benchmarks.soak` while the server is idle to repeat the 15-minute test. The server accepts one call at a time. Both checks use macOS Samantha to generate caller audio.

For the acoustic check, use Chrome with the MacBook microphone and speakers selected. Start a call and grant microphone access. Ask for a long story, say “mm-hmm,” then interrupt with a new question. Confirm that the acknowledgment lets the story continue, the new question stops it, and speaker output alone never triggers a turn. End the call to release the microphone.

## Memory regression check

With a 512 MiB reusable cache limit per MLX process, the voice worker ended at 5.2 GiB after 72 consecutive phrases in 84 seconds. Both other models stayed loaded and idle. Combined footprint sampled at output packets peaked at 51.6 GiB. A separate server termination check left zero child processes. The updated live server samples worker footprints every half second and unloads workers at 72 GiB. This threshold is a shutdown trigger and brief peaks can exceed it. The original 15-minute replay predates these changes.

## Phase 6.7

December 20, 2026 · M4 Max · 128 GB · synthetic calls and temporary SQLite databases. No physical microphone or speaker measurements.

| Check | Observed result |
| --- | --- |
| Background titles | 30/30 short titles matched their synthetic topic on inspection. The fixtures are short, English and single-topic. |
| Retrieval | 40/40 expected first results with local MiniLM. Includes 30 topic queries, eight date-filtered queries and two call positions. These are direct storage queries. |
| Spoken recall | Four synthetic questions passed for the latest call, two calls ago, yesterday and human migration. The topic example appeared in the latest call. |
| Cross-call continuation | A two-topic replay initially produced a recap or an incorrect denial. After resolving the last thread explicitly, Cadence explained the formation of Saturn’s rings. After deletion, it reported no matching summary. |
| Native playback simulation | The Swift protocol check returned 56 for seven times eight. The story replay interrupted after Pip’s introduction, flushed after 684 ms and completed 15 continuation phrases about Pip. |
| Repeat detection | Local MiniLM scored opposite actions above 0.95. A second content check preserved opened/closed and top/bottom. It stopped three clear paraphrases and allowed two borderline rewordings in a seven-pair probe. |
| Automated regression | 97 Python tests passed with all three switches on and again with them off. Browser memory and Swift session checks passed. |

### First returned audio

Five synthetic questions per mode per configuration. The clock starts when the replay sends the 320 ms packet containing the final audible caller sample and stops on the first received audio packet. Starting at the later thinking event gave a misleading 1 ms median because playback could already be buffered.

| Mode | Switches off | Switches on | Median change |
| --- | --- | --- | --- |
| Normal | 677, 680, 999, 1000, 999 ms | 677, 677, 1000, 1001, 1005 ms | 999 → 1000 ms (+1 ms) |
| Private | 683, 677, 1001, 1007, 1007 ms | 677, 677, 999, 1003, 1026 ms | 1001 → 999 ms (−2 ms) |

This small development comparison passed the 50 ms regression budget. It predates the final continuation and opposite-action adjustments. Packet timing is coarse and excludes speaker delay. Real-room conversation quality still needs a listening check.
