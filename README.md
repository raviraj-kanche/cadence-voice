# Fish Realtime1-Mini on Apple Silicon

A local, full-duplex speech-to-speech assistant for macOS. Speak into your Mac’s microphone, hear a spoken reply, and interrupt it with a new question. The microphone stays active during playback unless you mute it.

The app runs three Fish models on your Mac. It uses a browser for audio capture and playback and a Python server for inference. Once setup finishes, calls work offline without LM Studio, a cloud API, or an API key.

## Start a call

If you have already run setup, open Terminal in the project directory and run

```bash
./start.sh
```

1. Open [the local app](http://127.0.0.1:8765/) in Chrome if it didn't open there automatically. To skip automatic browser launch, use `./start.sh --no-browser`.
2. Wait for **Ready to talk**. All three model indicators should be filled.
3. Click **Start call** and allow microphone access. For the built-in audio setup, select the Mac microphone and speakers. The app requests browser echo cancellation.
4. Ask for a story, then interrupt with “Wait, what’s seven times eight?” The story should stop and the assistant should answer the new question.

**End call** releases the microphone and leaves the models loaded for the next call. Press **Ctrl+C** in the server terminal to stop the app and release model memory. The server accepts one call at a time.

## First-time setup

The tested machine was a MacBook Pro with an M4 Max, 128 GB of unified memory, and macOS 15.6. The project uses Apple Metal and macOS-specific memory monitoring. Smaller configurations have not been validated.

- Install Git, Python 3, `uv`, the Hugging Face CLI (`hf`), and FFmpeg. The replay tests also use the macOS `say` command with the Samantha voice.
- Allow about 40 GiB for model files plus additional space for dependencies, caches, and temporary downloads.
- Stop any existing server before setup. Setup loads its own copy of all three models for the final check.

From the project directory, run

```bash
command -v git python3 uv hf ffmpeg say
say -v '?' | grep Samantha
./setup.sh
./start.sh
```

[setup.sh](setup.sh) fetches pinned source revisions, patches the MLX speech generator for streaming and cancellation, creates two Python 3.12 environments, downloads the checkpoints, and runs an offline replay. The first setup requires internet access. Use [start.sh](start.sh) for subsequent launches.

## Voice and controls

The default voice uses [warm.wav](voices/warm.wav) and its [matching transcript](voices/warm.txt). The voice model receives a standard American English accent cue and a delivery cue for [everyday conversation](voices/everyday.wav), [gentle support](voices/gentle.wav), [playful replies](voices/playful.wav), or [clear instructions](voices/clear.wav). The first long gentle phrase can include a soft inhale. Pronunciation and expression can vary by sentence.

| Control | What it does |
| --- | --- |
| **Brief listening sounds** | Allows a quiet [mm-hmm](voices/mm-hmm.wav) or [uh-huh](voices/uh-huh.wav) during a pause after roughly six seconds of speech. Enabled by default. The browser remembers your choice. |
| **Mute** | Silences microphone input while replies continue to play. |
| **Stop reply** | Cancels the current answer and clears queued playback. The call stays open. |
| **Clear conversation** | Clears displayed replies and resets the active conversation context. |
| **Voice rasp** | Adds a texture effect to subsequent phrases. The default is 0%. The browser remembers the setting for the warm voice. |

[Warm preview](voices/warm-preview.wav) and [warm sample](voices/warm-sample.wav) are earlier generated examples. Only `voices/warm.wav` supplies the current voice reference. To change the speaker, place a WAV and matching same-name TXT transcript in [voices/](voices/), update the reference path in `Voice.__init__` in [workers.py](workers.py), and restart the server.

## How full duplex works

Audio flows in both directions at once. The assistant uses a cascade with an intermediate text reply.

| Stage | Local model | Role |
| --- | --- | --- |
| Turn detection | [Realtime1-Mini ATD](https://huggingface.co/fishaudio/realtime1-mini-atd) · PyTorch MPS BF16 | Monitors microphone audio during playback and signals speech, turn endings, and interruptions. |
| Response | [Realtime1-Mini Thinker](https://huggingface.co/pratikgx/realtime1-mini-thinker-mlx-4bit) · MLX 4-bit | Takes speech and conversation context as input and generates text phrases. |
| Speech | [Fish Audio S2-Pro](https://huggingface.co/mlx-community/fish-audio-s2-pro-bf16) · MLX INT4 at load time | Synthesizes each phrase using the voice reference and streams audio back to the browser. |

[index.html](index.html) and [mic.js](mic.js) capture 16 kHz microphone audio and play 44.1 kHz replies. [server.py](server.py) coordinates the three worker processes over a local WebSocket. It can start drafting before a turn ends, holds audio until the turn is confirmed, and tells the browser to discard queued audio on interruption.

The server binds to `127.0.0.1:8765`. The browser sends microphone audio to `/call` on that local server. [Model status](http://127.0.0.1:8765/status) reports readiness, errors, and memory use.

### Interruptions and listening sounds

The browser looks for four consecutive 20 ms windows of elevated microphone energy during a reply. It lowers the volume temporarily while the Fish detector decides whether to cancel playback. Background noise can also trigger a dip. The volume recovers automatically after quiet or 650 ms. This timing describes the software settings, not measured speaker latency.

The server allows one listening sound per open turn with about 30 seconds between sounds. It skips them during a pending answer or detector backlog. A clip can overlap the caller resuming speech. It stops before a full answer. The two clips were generated locally with the warm voice and stay out of conversation history. If you change speakers, disable listening sounds or replace both clips with mono 44.1 kHz 16-bit PCM WAVs.

## Verification

| Check | How to run | Output |
| --- | --- | --- |
| Microphone test | Run `node test_mic.cjs` with Node.js installed. | Checks the 80 ms trigger, release, noise bursts, and microphone frame sizes. |
| Conversation tests | Run `.venv/bin/python -m unittest test_conversation` without loading any models. | Checks delivery cues, cancellation, overlap, and listening sounds. |
| Short replay | Stop the server, then run `./start.sh --check`. | Rewrites [benchmark.json](benchmark.json) with detector and simulated interruption results. |
| 15-minute replay | Start the server, leave it idle, then run `.venv/bin/python soak.py` in a second terminal. | Rewrites [soak.json](soak.json) with timing, queue, and reply statistics. |
| Built-in audio | Start a real call in Chrome. Listen without speaking, say “mm-hmm” during a reply, then interrupt with a new question. | Check for self-triggering, unwanted stops, and how quickly the speakers actually go quiet. |

The recorded short replay matched all 26 detector decisions and sent a playback cancellation 389 ms after simulated speech began. This was one software measurement. Room acoustics, echo cancellation, and physical speaker delay require a live test. See [BENCHMARK.md](BENCHMARK.md) for methodology and the limitations of the older memory measurements.

## Troubleshooting

- **Server unavailable or models still loading.** Check the server terminal and [model status](http://127.0.0.1:8765/status). If files are missing, stop the server and rerun `./setup.sh` with internet access.
- **Call closes immediately.** End any call in another tab or wait for the replay to finish. Use the local app URL above.
- **No microphone or repeated self-interruptions.** Check Chrome’s site permission, macOS microphone access, and the selected input and output devices. Lower speaker volume and repeat the built-in audio check.
- **High memory pressure.** Run only one server or offline check at a time. The workers used about 52 GiB in local testing. The server unloads them when sampled usage reaches 72 GiB. Brief peaks can exceed that threshold. Free memory and restart the server after an unload.
