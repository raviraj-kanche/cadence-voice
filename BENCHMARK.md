# Fish Realtime1-Mini on Apple M4 Max

Tested December 14–16, 2026 on a 128 GB MacBook Pro running macOS 15.6. The server used local weights, with Hugging Face and Transformers offline mode enabled. Thinker and S2-Pro ran in MLX 4-bit. Phase 3 used PyTorch MPS BF16 for turn detection. The detector gets priority during concurrent generation.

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

Run `.venv/bin/python check_atd.py mlx-4bit` with the server stopped. Repeat with `mlx-8bit` and `mlx-bf16`, then run `.atd/bin/python check_atd.py torch`. These tests use the official sample, silence, playback overlap, the local acknowledgment clip and forced quiet and hard context resets. A fixture match measures decoded decisions on this sample only. Raw logits can differ across backends.

All four configurations detected a new speaker during playback and preserved the chunk counter across both context resets. Directly injecting `voices/mm-hmm.wav` as caller audio during playback exposed an existing false interruption. Cadence's fast interruption rule fired on the first speech frame. Fish classified the next frame as a backchannel. No new user turn opened. The check reports this warning separately and rejects an unexpected turn start. The test bypasses the microphone and browser echo cancellation.

### MLX 4-bit sustained replay and browser check

The [900-second WebSocket replay](soak.json) returned 2,812 detector results for 2,812 frames. It produced 58 replies and counted 11 flushes during simulated playback. Detector time was 41 ms median and 55 ms p95. The queue reached one frame and ended empty. Median synthesis was 2.18×. Median confirmed turn end to simulated playback was 368.5 ms, compared with 339 ms in the older December 14 run. Detector improvement alone does not establish a faster end-to-end reply.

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

The [three-worker replay](benchmark.json) peaked at 36.4 GiB, down from 52.2 GiB. Turn detection matched 26 of 26 decisions. The first two turn-to-audio times were 1,588 ms and 231 ms, with a 404 ms interruption and 1.61× synthesis on the completed answer. Another server was running an open call on the same GPU. These timings do not establish an end-to-end speedup.

Run `.venv/bin/python check_decoder.py` to compare the previous full-prefix decoder with the new implementation. For 245 synthetic codec frames, the repeated trial took 2.503 seconds for full decoding and 0.616 seconds for the optimized decoder. The peak absolute difference was about 0.0000006 on normalized samples. These times exclude text generation and speech token generation. With rasp enabled, the filter still uses the full waveform to preserve continuity.

An experimental 10-frame first packet exposed a playback gap under concurrent load. A separate 90-second replay of that experimental configuration produced six replies and one interruption at a median 1.16× synthesis speed. The application retains the previous 16-frame first packet. A dedicated long run with the final configuration is still needed.

## December 15 conversation update

The earlier short replay matched 26 of 26 detector decisions. The server sent the stop command 389 ms after simulated speech onset and answered “Fifty-six.” The peak worker footprint was 52.2 GiB and synthesis ran at 1.67× playback speed. The 395 ms result below is an earlier single trial. The difference is too small to establish a speedup.

A separate muted Chrome test with simulated server messages and prerecorded input exercised the temporary volume dip, recovery, and listening clip. Only the full reply appeared in conversation history. The offline replay does not measure browser volume changes.

## December 14 results

- The original FP32 detector fell over three seconds behind during concurrent synthesis. With BF16, shorter computation chunks and GPU priority, all 26 official fixture decisions matched. In a synthetic interruption test the server issued a flush 395 ms after the simulated caller started speaking. The new answer to seven times eight was “Fifty-six.” The short answer synthesized at 1.77× playback speed. The combined worker physical footprint peaked at 52.1 GiB during this replay.
- Before cache limits were added, the 900-second WebSocket replay sent 2,812 audio frames and received 2,812 detector results, with 58 replies and 13 interruptions during simulated playback. Median detector time was 108 ms and p95 was 194 ms per 320 ms frame. Peak pending audio reached six frames (1.92 seconds), ending at zero. Median synthesis speed was 1.35× playback speed. The original 27.8 GB RSS result severely understated memory use. Activity Monitor subsequently showed 91.23 GB for S2-Pro alone. The dashboard and both test scripts now use the macOS physical footprint for each worker. See [soak.json](soak.json).
- Median time from confirmed end of turn to simulated playback was 339 ms. This excludes turn detection and physical speaker delay. A Chrome test with prerecorded speech through the microphone worklet returned “The capital city of Japan is Tokyo.” Chrome reported 530 ms from confirmed turn end to scheduling playback and 1.32× synthesis speed. Playback completion, mute, stop, clear and hangup were exercised with muted test hardware.
- Live built-in microphone and speaker echo suppression, acknowledgment handling in a real room, audible playback quality, and physical time to silence after a flush require a live call. The short interruption measurement is a single trial.

## Reproduction

Run `./setup.sh` on a fresh installation with uv, hf, Git, Python 3 and FFmpeg. It downloads about 42 GB of checkpoints and runs the offline check. Use `./start.sh --check` to repeat the short test with the server stopped. Start with `./start.sh`, then run `.venv/bin/python soak.py` while the server is idle to repeat the 15-minute test. The server accepts one call at a time. Both checks use macOS Samantha to generate caller audio.

For the acoustic check, use Chrome with the MacBook microphone and speakers selected. Start a call and grant microphone access. Ask for a long story, say “mm-hmm,” then interrupt with a new question. Confirm that the acknowledgment lets the story continue, the new question stops it, and speaker output alone never triggers a turn. End the call to release the microphone.

## Memory regression check

With a 512 MiB reusable cache limit per MLX process, the voice worker ended at 5.2 GiB after 72 consecutive phrases in 84 seconds. Both other models stayed loaded and idle. Combined footprint sampled at output packets peaked at 51.6 GiB. A separate server termination check left zero child processes. The updated live server samples worker footprints every half second and unloads workers at 72 GiB. This threshold is a shutdown trigger and brief peaks can exceed it. The original 15-minute replay predates these changes.
