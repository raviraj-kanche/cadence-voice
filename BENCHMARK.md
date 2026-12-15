# Fish Realtime1-Mini on Apple M4 Max

Tested December 14, 2026 on a 128 GB MacBook Pro running macOS 15.6. The server used local weights, with Hugging Face and Transformers offline mode enabled. The Thinker ran in MLX 4-bit, S2-Pro in MLX INT4, and the official detector in PyTorch MPS BF16 with eight-token delta-rule chunks. The detector gets priority during concurrent generation.

## December 15 conversation update

The [latest short replay](benchmark.json) matched 26 of 26 detector decisions. The server sent the stop command 389 ms after simulated speech onset and answered “Fifty-six.” The peak worker footprint was 52.2 GiB and synthesis ran at 1.67× playback speed. The 395 ms result below is an earlier single trial. The difference is too small to establish a speedup.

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
