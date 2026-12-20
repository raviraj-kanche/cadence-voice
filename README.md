<p align="center">
  <img src="docs/assets/cadence.svg" width="100%" alt="Cadence — Full-duplex voice for Apple silicon">
</p>

<h1 align="center">A voice assistant that lives on your Mac</h1>

<p align="center">
  Interrupt a story. Ask a question. Come back tomorrow and pick up where you left off.<br>
  Once the models are downloaded, Cadence works offline without an API key.<br>
  <strong>Built with Fish Audio</strong> · <a href="docs/DISTRIBUTION.md">Research and noncommercial use</a>
</p>

<p align="center">
  <a href="https://github.com/raviraj-kanche/cadence-voice/releases/tag/v0.6.7-beta.1"><strong>Download Mac beta</strong></a> &nbsp; · &nbsp;
  <a href="#quick-start"><strong>Quick start</strong></a> &nbsp; · &nbsp;
  <a href="docs/assets/cadence-demo.mp4?raw=true"><strong>Watch demo</strong></a> &nbsp; · &nbsp;
  <a href="docs/GUIDE.md">User guide</a> &nbsp; · &nbsp;
  <a href="benchmarks/competitive/README.md">Benchmarks</a> &nbsp; · &nbsp;
  <a href="docs/plans/README.md">Roadmap</a>
</p>

[![Watch the one-minute Cadence demo. A caller interrupts a story to turn an astronaut into a penguin.](docs/assets/cadence-demo.jpg)](docs/assets/cadence-demo.mp4?raw=true)

<p align="center">
  <a href="docs/assets/cadence-demo.mp4?raw=true"><strong>Watch or download the 60-second demo</strong></a> · MP4, 5 MB · <a href="docs/assets/cadence-demo.vtt">English captions</a>
</p>

The demo pairs a synthetic caller with real replies from Cadence on an M4 Max. Listen for the interruption at **0:23**, recall in a new call at **0:37**, and two ways of saying the same line at **0:45**. The animation follows edited excerpts from two calls using isolated test memory.

## Try interrupting it

Ask for a story about a penguin on a boat. Halfway through the first sentence, ask **“Stop. What’s two plus two?”** Then ask **“Which animal was the story about?”**

Cadence keeps listening while it speaks. It can stop for a new question, let a quick “mm-hmm” pass, and remember the original request even if you cut the first reply short. [See how that test went](benchmarks/competitive/README.md#results).

![Cadence’s native macOS app showing the Warm voice, call controls and sample conversation history](docs/assets/cadence-mac.png)

### What stays on your Mac

- **Your voice.** Fish hears speech directly, without a separate transcription step. Cadence keeps call audio out of persistent memory.
- **Your conversations.** Normal calls can save facts, preferences, plans and short summaries locally. Search titles in **Memory**, ask “What did we discuss yesterday?” or say “Continue where we left off.” Cadence uses saved summaries, so it can miss details. [How recall and repetition checks work](docs/plans/phase-6.7-conversational-intelligence.md)
- **Your choice.** Turn on **Private** before a call to skip both reading and saving memories. Your custom instructions still apply.

[How memory works](docs/GUIDE.md#local-memory) · [Voice and controls](docs/GUIDE.md#voice-and-controls) · [Interruption settings](docs/GUIDE.md#interruptions-and-listening-sounds)

## Hear the Warm voice

<a href="voices/warm-expression-preview.wav?raw=true">
  <picture>
    <source media="(max-width: 600px)" srcset="docs/assets/warm-mobile.svg">
    <img src="docs/assets/warm.svg" width="100%" alt="Warm voice demo · normal, happy, excited, sad, angry and empathetic · 24 seconds">
  </picture>
</a>

<p align="center"><em>“I can’t believe you did that. I never saw it coming.”</em><br>
One voice, six moods. <a href="voices/warm-expression-preview.wav?raw=true">Download the 24-second comparison</a> · 2 MB</p>

## Quick start

**Apple silicon · macOS 15+** · [Download Cadence 0.6.7 beta 1](https://github.com/raviraj-kanche/cadence-voice/releases/download/v0.6.7-beta.1/Cadence.dmg) for a clean install. This beta is ad hoc signed and has not been notarized. macOS may block it. [Read the installation and upgrade notes](docs/DISTRIBUTION.md#install-the-beta).

To build from source or use Chrome with the same local engine, follow the steps below.

| Before you start | What to expect |
| --- | --- |
| Mac | Tested on an M4 Max with 128 GB of unified memory and macOS 15.6. Smaller Macs haven’t been validated. |
| Memory | The three model workers peaked at **31 GiB** in a [30-minute replay](docs/BENCHMARK.md). Leave room for macOS and other apps. |
| Storage | About **40 GiB** for model files, plus dependencies, caches and temporary downloads. |
| Tools | Git, Python 3, uv, Hugging Face CLI (`hf`), FFmpeg and the macOS Samantha voice. The native app also needs macOS 15+ and Xcode 16.2 or compatible. |

**1. Download the models and run the setup check.** Internet access is required for this step. Stop any existing Cadence server first.

```bash
git clone https://github.com/raviraj-kanche/cadence-voice.git
cd cadence-voice
./setup.sh
```

**2. Choose how to talk.** For the native Mac app, build and install it once.

```bash
./apps/macos/build.sh --install
open "$HOME/Applications/Cadence.app"
```

Keep the project folder in place. The app uses the models and Python environment in this checkout. On later launches, open **Cadence** from Spotlight.

For Chrome, skip the native build and run this from the project folder.

```bash
./start.sh
```

**3. Wait for “Ready to talk.”** Select **Start Call** and allow microphone access. The built-in microphone and speakers work with echo cancellation. **End Call** releases the microphone. Quit the Mac app with **⌘Q** to unload the models.

[Setup checks](docs/GUIDE.md#first-time-setup) · [Chrome instructions](docs/GUIDE.md#start-a-call-in-chrome) · [Unload all models](docs/GUIDE.md#stop-the-server-and-unload-all-three-models) · [Troubleshooting](docs/GUIDE.md#troubleshooting)

## How it works

Three Fish models run side by side on Apple silicon. The turn detector stays active while the other two prepare and speak a reply.

| Model | Role |
| --- | --- |
| [Realtime1-Mini ATD](https://huggingface.co/fishaudio/realtime1-mini-atd) | Tracks pauses, acknowledgments and interruptions every 320 ms. |
| [Realtime1-Mini Thinker](https://huggingface.co/pratikgx/realtime1-mini-thinker-mlx-4bit) | Processes incoming speech, selects the delivery and requests relevant memories. |
| [S2-Pro](https://huggingface.co/mlx-community/fish-audio-s2-pro-bf16) | Streams speech using the selected voice reference. Warm is the default. |

A small [MiniLM model](https://huggingface.co/mlx-community/all-MiniLM-L6-v2-4bit) helps search local memories. The [engine guide](docs/GUIDE.md#how-full-duplex-works) explains shared audio encoding, speculative replies and cancellation.

### How fast does it feel?

In two short replays on the M4 Max, median time from the caller finishing to detected speech output was **0.97–1.02 seconds** with Natural pauses. Both runs answered all four short questions correctly. These are simulated playback results from a small test. Physical speaker delay and real-room echo can change the experience.

[Compare Cadence, MLX-Audio and Moshi](benchmarks/competitive/README.md) · [Inspect the raw results](benchmarks/competitive/results.json) · [Run the tests](docs/GUIDE.md#verification)

## Help test Cadence

Trying it on a different Mac? [Share a hardware report](https://github.com/raviraj-kanche/cadence-voice/issues/new?template=hardware.yml) with your chip, unified memory and whether you could interrupt a story cleanly. Please leave out private conversations, saved memories and recordings.

[Native app](apps/macos/) · [Web client](apps/web/) · [Python engine](src/cadence/) · [Project layout](docs/GUIDE.md#project-layout) · [Development plans](docs/plans/)
