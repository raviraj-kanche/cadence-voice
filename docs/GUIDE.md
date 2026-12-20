# Cadence Voice user guide

[Back to Cadence](../README.md) · [Setup](#first-time-setup) · [Mac app](#native-mac-app) · [Chrome](#start-a-call-in-chrome) · [Unload models](#stop-the-server-and-unload-all-three-models) · [Troubleshooting](#troubleshooting)

A local, full-duplex speech-to-speech assistant for macOS. Speak into your Mac’s microphone, hear a spoken reply, and interrupt it with a new question. The microphone stays active during playback unless you mute it.

Cadence runs Fish Realtime1-Mini and S2-Pro on Apple Silicon. The native SwiftUI app and the Chrome client share a local Python inference server. Once setup finishes, calls work offline without LM Studio, a cloud API, or an API key.

## Project layout

| Directory | Contents |
| --- | --- |
| [apps/macos](../apps/macos/) · [apps/web](../apps/web/) | Native Mac app and browser client |
| [src/cadence](../src/cadence/) | Local server, model workers, [inference](../src/cadence/inference/) and [memory](../src/cadence/memory/) |
| [voices](../voices/) | Voice references and matching text |
| [tests](../tests/) | Python and browser regression tests |
| [scripts](../scripts/) | Model validation, memory checks and setup utilities |
| [benchmarks](../benchmarks/) | Replay tools and measured results |
| [docs](./) | [Performance notes](BENCHMARK.md) and [plans](plans/) |

Run the commands below from the repository root. Keep local models and environments in place when updating an existing checkout.

## Native Mac app

After [first-time setup](#first-time-setup), use macOS 15 or later and Xcode 16.2 or compatible. From this folder, build and open the app with

```bash
./apps/macos/build.sh --install
open "$HOME/Applications/Cadence.app"
```

Once installed, open **Cadence** from Spotlight. The app uses this checkout’s Python environment, models and voice files. Rebuild if you move the folder. Quit Cadence before reinstalling. The installer backs up an existing Cadence build in `~/Applications`. This locally signed build is for this Mac. It is not notarized for distribution.

1. Wait for **Ready to talk**. Cadence reuses the running local server or starts one without opening Chrome. Only one client can be in a call.
2. In **Settings → Audio**, choose the built-in microphone and speakers or leave both at System Default if macOS already uses them. Echo cancellation is enabled by default. **Test microphone** displays the input level for ten seconds without sending audio to the server.
3. For a call without saved context, turn on **Private** before starting. This hides memory and skips recall and saving. Personal instructions from Settings still apply. The private default for future launches is in Settings.
4. Click **Start Call** and allow microphone access. If access was denied, check **System Settings → Privacy & Security → Microphone**. Ask for a story, then interrupt with a new question. Check that the Mac does not respond to its own speakers. **End Call** releases the microphone. Closing the window keeps the call active.
5. Use **Memory** to search, edit or delete local facts and summaries after a call. The call history displays the assistant’s played replies. **Clear** resets the current conversation without deleting saved memories.

The default reference is [warm.wav](../voices/warm.wav). Change the voice, rasp, listening sounds, tone, instructions and reply length before a call. Voice previews play the reference file. The menu bar controls and floating panel share the main call.

| Shortcut | Action |
| --- | --- |
| Option Space | Toggle the floating panel without starting a call |
| Command Return | Start or end a call |
| Command Shift M | Mute or unmute |
| Command . | Stop the current reply |
| Command , | Open Settings |

Change the global shortcut in Settings if another app uses it. If macOS requests approval for launch at login, open **System Settings → General → Login Items**. Sleep or a device configuration change ends the audio session. Start a new call once the devices are ready.

**Models → Unload All** stops the server and all three workers. **Restart Engine** applies the selected detector. **Quit Cadence (⌘Q)** ends the native call and unloads all models, including when the server was started from Terminal. **Close Window (⌘W)** leaves Cadence and the models running. If another client is on a call, Cadence asks before quitting without confirmed shutdown. End the browser call and retry to unload everything. To avoid loading the models at launch, turn off auto-load in Settings.

### Native checks and rollback

- For a brief built-in hardware test, quit Cadence and run `open "$HOME/Applications/Cadence.app" --args --check-audio`. This activates the microphone with echo cancellation, discards the captured packets locally and plays silence. It checks playback completion without starting a model call. The banner reports the client sample rates and result. Dismiss it before starting a call.
- For an audible test, quit Cadence and run `open "$HOME/Applications/Cadence.app" --args --check-speech`. Cadence plays the Warm reference in streamed packets through the default speakers with voice processing enabled. Microphone audio is discarded locally. The test reports the number of completed packets and playback duration.
- Run `./apps/macos/test-audio.sh` for accelerated offline audio checks. This does not measure acoustic echo or real speaker latency.
- With the normal server stopped, run `./start.sh --test-memory --no-browser`. Once all three workers are ready, run `./apps/macos/test-protocol.sh` from another terminal for a synthetic native call. Stop the temporary server with Ctrl+C when done.
- The [native plan](plans/phase-5-native-macos-app.md) lists the remaining hardware and accessibility checks. To use Chrome with this version, quit the app and follow the instructions below. To revert the code to the Phase 4 checkpoint, first preserve any local changes, unload the models, quit Cadence and run `git switch -c restore-phase-4 pre-phase-5` in a clean checkout. Start with `./start.sh`. Switching code does not restore or remove the SQLite database.

## Start a call in Chrome

If you have already run setup, open Terminal in the project directory and run

```bash
./start.sh
```

1. Open [the local app](http://127.0.0.1:8765/) in Chrome if it didn't open there automatically. To skip automatic browser launch, use `./start.sh --no-browser`.
2. Wait for **Ready to talk**. All three model indicators should be filled.
3. Click **Start call** and allow microphone access. For the built-in audio setup, select the Mac microphone and speakers. The call screen shows the microphone name and browser-reported echo cancellation setting.
4. Ask for a story, then interrupt with “Wait, what’s seven times eight?” The story should stop and the assistant should answer the new question.

The server accepts one call at a time. **End call** releases the microphone and leaves the models loaded for the next call.

The native app uses a per-launch access key in the owner-only, Git-ignored file `.cadence-native` for native status, calls, saved memory and shutdown. Keep it private. Chrome uses same-origin checks for calls and saved memory. Public loopback status contains no saved text.

## Stop the server and unload all three models

Press **Ctrl+C** in the terminal running `./start.sh`. This stops the server and releases the memory used by ATD, Thinker, and S2-Pro. The downloaded weights stay on disk.

If the server is running in the background, open a terminal in the project directory and run this block. It checks the listener's working directory and command before sending the shutdown signal.

```bash
pid=$(lsof -nP -tiTCP:8765 -sTCP:LISTEN)
if [ -n "$pid" ] &&
   lsof -a -p "$pid" -d cwd -Fn | grep -Fxq "n$(pwd -P)" &&
   ps -p "$pid" -o command= | grep -Eq '^([^ ]*/)?python[0-9.]* -m src\.cadence\.server( |$)'; then
  kill -TERM "$pid"
else
  echo "No matching Cadence server found. No signal sent."
fi
```

Run `./start.sh` again when you want to reload the models.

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

[setup.sh](../setup.sh) fetches pinned source revisions, patches the MLX speech generator for streaming and cancellation, creates two Python 3.12 environments, downloads the checkpoints, and runs an offline replay. The first setup requires internet access. Use [start.sh](../start.sh) for subsequent launches.

## Local memory

Normal Mac and browser calls automatically save durable facts, preferences, plans and meaningful short summaries for one person on this Mac. If you already installed Phase 3.5, get the new [MiniLM 4-bit checkpoint](https://huggingface.co/mlx-community/all-MiniLM-L6-v2-4bit) once, then restart the server.

```bash
hf download mlx-community/all-MiniLM-L6-v2-4bit --revision 128ca2da88d925829a17fb5ddfdc86b42eb58fb2 --exclude '*.py' --local-dir models/memory
./start.sh
```

- **Try it.** Say “Remember that I prefer black coffee.” End the call, wait for **Saving…** to finish and check **Memory**. Start another call and ask “How do I like my coffee?”
- **Identity.** After a normal call, open **Memory → Identity**. Existing and newly detected caller names require **Confirm** or **Edit and Confirm** before use. Dismiss incorrect names. Only a confirmed name gets a reserved slot in the five-note context. A proposed replacement leaves the previous name in place until approval. Delete the previous name to stop using it immediately.
- **Needs Review.** Check uncertain details and proposed corrections alongside the current value. Confirm, edit and confirm, or dismiss them. Pending items stay outside automatic recall, similarity search and call summaries. A high-confidence explicit correction can replace an automatic fact when the old topic matches. Changes to manually confirmed facts require review.
- **Saved.** Search within each section. End the call before pinning, editing or deleting notes. “Forget my coffee preference” can remove one matching fact by voice. Deleting a fact also clears its pending changes. Search-only records are retained for manual inspection. A spoken acknowledgment alone does not guarantee a write.
- **Review Suggestions.** In the Mac app, open **Memory** after a call. MiniLM flags related facts with different wording at cosine similarity of 0.88 or higher. **Keep Both** and **Dismiss** hide the pair until a fact changes. **Merge and Edit** lets you check the wording before you confirm replacement. Exact duplicates with the same normalized subject and text consolidate automatically. Separate call summaries stay separate.
- **Private call.** Select before starting. Cadence skips reading and writing saved notes, hides the panel and clears displayed replies at hangup. Extended context keeps up to twelve recent exchanges and a temporary brief during the call. Turn it off for up to five exchanges. Earlier normal calls can finish saving independently.
- **Clear conversation** resets the live conversation only. Saved memories persist until edited or deleted. Deleting a fact removes its stored vector and invalidates outstanding extraction jobs. Review any separate summaries or manually entered notes that mention the same detail.

### Phase 6.5 conversation recall

Ask “What did we discuss last time?”, “What did we discuss two calls ago?”, “What did we talk about yesterday?” or “When did we discuss human evolution?” You can also ask to continue a previous discussion.

- A normal call silently preloads the latest eligible previous summary alongside confirmed identity and prioritized notes. Cadence supplies the summary text to the Thinker after it selects a period or topic so another date’s summary cannot be mistaken for the answer. The five-note startup limit still applies. Earlier pinned summaries can occupy remaining slots.
- “Last call” and “two calls ago” count **saved summaries**. Calls without eligible summaries, private calls and the active call are excluded. A recap can therefore refer to an earlier conversation. Explicit positional searches announce the saved date.
- Dates use the summary’s original creation time in the Mac’s local timezone. Last week runs Monday through Sunday. Editing a summary does not move it to a later call.
- A historical search returns up to five complete saved summaries, each up to 480 characters. Topics are matched using words and local MiniLM embeddings. An empty lookup leaves normal context intact. The app can only recover information retained in the saved summaries.
- Existing records work without a database migration. Search-only entries, pending changes and unconfirmed names remain excluded.

### Phase 6.3 memory priority

The local Thinker classifies caller turns in the background. It skips greetings, small talk, temporary moods and sensitive details. Confidence and importance are model estimates. A confidence below 80% sends a proposed fact for review. The ranking combines 40% importance, 25% distinct calls mentioning the same fact (capped at five), 20% recency and 15% confidence. Looking up a fact does not reinforce it. Older records start at zero counted mentions, using the previous update time as a fallback date.

Recency halves every 180 days for facts and preferences, 30 days for plans and 14 days for summaries. Age never deletes a note. Pins take priority at startup. Direct searches favor matching topics, then use MiniLM similarity and priority. Call summaries are limited to meaningful discussions without extracted facts to avoid copying correctable values.

### Save results

Both clients show the most recent background result outside private mode. In the Mac app, **Models → Memory since launch** counts completed jobs, saved jobs, skipped jobs and failures. A job can save several facts. A spoken acknowledgment can come before memory processing finishes.

| Status | Meaning |
|---|---|
| Saving… | Confirmed speech is waiting for extraction or a database write. |
| Saved | Cadence checked the written text and embedding presence inside the SQLite transaction and the commit succeeded. The label distinguishes facts from a summary. |
| Needs review | A proposed change is waiting in Needs Review or Identity. |
| Reinforced | A different call restated an existing fact. |
| Skipped | Nothing changed. This includes duplicate values, private or sensitive content filtered from a normal call, and turns without useful details. |
| Failed | Cadence could not complete an operation. Check the warning and saved details. |

A malformed individual fact can be skipped while other valid facts save. Sensitive turns are still excluded as a whole. Corrections can reuse an exact topic, including an explicitly identified earlier topic with matching words. Similarity alone never authorizes replacement. Search gives exact topic matches priority alongside MiniLM results. Unclear corrections may still require review.

Ending a normal call lets Fish finish processing received frames and confirm a final pause using silence. It cannot recover unsent audio or guarantee that a fragment is recognized. Private calls bypass saving. Normal Mac shutdown waits for pending saves. A stalled save blocks unloading and surfaces an error after the wait. Force-quitting can still lose work. Close the call and wait for pending writes before editing saved memories.

The existing Thinker analyzes confirmed caller turns in the background, without feeding assistant replies to the extractor. Short summaries combine recent topics from the same call. A small MLX text encoder ranks saved notes by similarity. Up to five notes are preloaded. Explicit lookup results are passed separately. Direct recall questions can trigger an additional search before speaking. Extraction yields to turn detection, speech synthesis and live requests. Busy sessions, abrupt shutdowns and imperfect recognition can cause missed or incorrect notes.

SQLite stores text, timestamps, topic labels and embeddings in `~/Library/Application Support/Cadence/memory.sqlite3`. The directory and database have owner-only permissions. The database is not separately encrypted. Anyone using this Mac account can access the app. Cadence does not intentionally persist recordings, audio features or full transcripts. The model and pattern filters try to exclude secrets and sensitive topics but cannot guarantee detection. Use **Private call** for sensitive conversations.

On upgrade from schema 6, Cadence verifies an owner-only backup named `pre-phase-6.3-*.sqlite3` (older schemas use `pre-phase-6-*.sqlite3`) in the same directory before migration. The backup is outside live recall. It retains old details even after you delete them from the app. Remove it separately once you no longer need rollback.

The browser requests `/call?memory=on` or `/call?memory=private`. Clients omitting the setting default to private. The same-origin Memory panel uses `POST /memory`. The `/status` endpoint reports queue counts and warnings without saved content. If the Thinker returns malformed JSON, Cadence retries summarization once. A warning clears when the affected operation succeeds. The cumulative `memory_failures` count and `last_memory_failure` operation and exception type remain available until restart. Check Memory for anything missing from a failed turn. If memory cannot load, calls continue without personalization.

## Turn detector backends

The default is **MLX 4-bit**. Choose one command below to select a detector at startup. Stop the previous server first. The model indicators and `/status` show the active backend.

```bash
./start.sh --atd-backend mlx-4bit
./start.sh --atd-backend mlx-8bit
./start.sh --atd-backend mlx-bf16
./start.sh --atd-backend torch
```

The MLX versions run in the same Python environment as Thinker and S2-Pro, each in its own worker. They load the original Fish ATD checkpoint and reuse the Thinker package’s mel transform and encoder architecture with ATD weights. The quantized versions convert decoder linear layers in memory at startup. Audio encoding, token embeddings and small delta-rule control projections keep their original precision. Only the required input and turn-token embedding rows stay resident. No converted checkpoint is written to disk.

Use `--atd-backend torch` to return to the previous PyTorch MPS BF16 detector. Setup retains its separate `.atd` environment. All four choices use the same voice, 320 ms frames, Fish turn rules and Cadence interruption thresholds.

## Phase 6.4 Thinker options

Both features are **enabled by default**. Open Cadence normally to start both automatically. The [Phase 6.4 replay](BENCHMARK.md) reused all 116 eligible encodings without playback gaps. Median synthesis reached 2.06× against a 2.2× release goal.

Cadence adapts the [MLX-Audio Fish streaming approach](https://github.com/Neywa-Labs/mlx-audio/blob/main/mlx_audio/stt/models/fish_omni/README.md) to its existing 4-bit Thinker. It uses the locally installed weights and needs no additional runtime or database migration.

- **Shared encoding** lets a confirmed memory job use the reply’s audio features after checking the memory generation, call, turn and exact samples. An early hangup or cache miss falls back to processing the original audio. Private calls never submit memory jobs.
- **Streaming Thinker** prepares one-second audio blocks and the language cache during speech. The final request checks the audio prefix, prompt and history. Resumed speech cancels a tentative draft. If streaming preparation fails, Cadence can process the complete utterance again before sending a reply.

For manual testing, stop the existing server first. The first command uses both defaults. The second disables both for that server session.

```bash
./start.sh --no-browser
./start.sh --no-shared-encoding --no-streaming-thinker
```

Mix the switches to isolate either optimization. The local `/status` response includes the selected flags and cumulative `encoding` counts and timings in milliseconds. `shared_hits` and `shared_misses` count extraction reuse attempts. `stream_blocks`, `stream_hits`, `stream_resets` and `stream_fallbacks` measure incremental processing. `encode_ms` covers encoder work across replies and memory. `tail_ms` covers the encoder work remaining at draft time. These diagnostics omit private turns and reset on restart.

## Voice and controls

The default voice uses [warm.wav](../voices/warm.wav) and its [matching transcript](../voices/warm.txt). The voice model receives a standard American English accent cue and a delivery cue for [everyday conversation](../voices/everyday.wav), [gentle support](../voices/gentle.wav), [playful replies](../voices/playful.wav), or [clear instructions](../voices/clear.wav). The first long gentle phrase can include a soft inhale. Pronunciation and expression can vary by sentence.

| Control | What it does |
| --- | --- |
| **Brief listening sounds** | Allows a quiet [mm-hmm](../voices/mm-hmm.wav) or [uh-huh](../voices/uh-huh.wav) during a pause after roughly six seconds of speech. Enabled by default. The browser remembers your choice. |
| **Mute** | Silences microphone input while replies continue to play. |
| **Stop reply** | Cancels the current answer and clears queued playback. The call stays open. |
| **Clear conversation** | Clears displayed replies and resets the active conversation context. |
| **Voice rasp** | Adds a texture effect to subsequent phrases. The default is 0%. The browser remembers the setting for the warm voice. |

[Warm preview](../voices/warm-preview.wav) and [warm sample](../voices/warm-sample.wav) are earlier generated examples. Only `voices/warm.wav` supplies the current voice reference. To change the speaker, place a WAV and matching same-name TXT transcript in [voices/](../voices/), update the reference path in `Voice.__init__` in [workers.py](../src/cadence/workers.py), and restart the server.

## How full duplex works

Audio flows in both directions at once. The assistant uses a cascade with an intermediate text reply.

| Stage | Local model | Role |
| --- | --- | --- |
| Turn detection | [Realtime1-Mini ATD](https://huggingface.co/fishaudio/realtime1-mini-atd) · MLX 4-bit by default | Monitors microphone audio during playback and signals speech, turn endings, and interruptions. |
| Response | [Realtime1-Mini Thinker](https://huggingface.co/pratikgx/realtime1-mini-thinker-mlx-4bit) · MLX 4-bit | Takes speech and conversation context as input and generates text phrases. |
| Speech | [Fish Audio S2-Pro](https://huggingface.co/mlx-community/fish-audio-s2-pro-bf16) · MLX INT4 at load time | Synthesizes each phrase using the voice reference and streams audio to the active client. |

[index.html](../apps/web/index.html) and [mic.js](../apps/web/mic.js) capture 16 kHz microphone audio and play 44.1 kHz replies. [server.py](../src/cadence/server.py) coordinates the three worker processes over a local WebSocket. It can start drafting before a turn ends, holds audio until the turn is confirmed, and tells the client to discard queued audio on interruption.

The server binds to `127.0.0.1:8765`. Both clients send microphone audio to `/call` on that local server. [Model status](http://127.0.0.1:8765/status) reports readiness, errors, and memory use.

### Repeated speech

The Thinker uses low-temperature sampling for spoken prose with a small penalty on the last 80 generated tokens. It keeps the opening routing decision, memory extraction and rolling summaries deterministic. Before speech synthesis, Cadence stops a reply when it detects an immediate duplicate sentence of four or more words, a recurring short sentence, or a repeated word sequence. Short emphasis is allowed. A deliberate request for multiple identical sentences can be shortened too. Repeated long answers are condensed in the next prompt. Conversation history still shows completed phrases.

S2-Pro also has a per-phrase duration limit based on spoken text, excluding delivery cues. A capped phrase is excluded from completed history. The local [status endpoint](http://127.0.0.1:8765/status) reports `repeat_stops` for detected text loops and `voice_limits` for phrases that reached their audio budget. Counts reset on server restart, include speculative generation and exclude private calls. They contain no text or audio. A duration limit alone cannot establish that the voice repeated itself.

### Interruptions and listening sounds

Both clients keep speaking until Fish confirms a new user turn. This can add a few hundred milliseconds to voice interruptions. **Stop Reply** remains immediate. The browser keeps playback volume steady during background sounds.

In **Settings → Conversation**, choose **Natural** for everyday pauses, **Patient** for longer thinking pauses or **Quick** for shorter gaps. The **Expressive** default varies the delivery of the selected voice. [Listen to Warm](../voices/warm-expression-preview.wav) saying the same line in normal, happy, excited, sad, angry and empathetic tones. You can ask for an acted emotion directly. Choose **Subtle** or **Steady** for less variation. **Models** shows turn timing, interruptions, canceled drafts and context use. See [Phase 6 notes](phase-6.md).

Story requests ask for a complete narrative. Saying “continue” asks Cadence to pick up from the last completed phrase. The maximum response lengths are 128 tokens for Brief, 384 for Standard and 640 for Detailed. These are upper bounds, so a long narrative can still reach its limit.

With echo cancellation enabled, the Mac app leaves reply volume steady until Fish confirms an interruption. It converts the 44.1 kHz speech stream continuously to the device rate before scheduling playback. With echo cancellation off, microphone activity can temporarily lower the volume.

The server allows one listening sound per open turn with about 30 seconds between sounds. It skips them during a pending answer or detector backlog. A clip can overlap the caller resuming speech. It stops before a full answer. The two clips were generated locally with the warm voice and stay out of conversation history. If you change speakers, disable listening sounds or replace both clips with mono 44.1 kHz 16-bit PCM WAVs.

## Performance on Apple Silicon

The [Phase 6.6 comparison](../benchmarks/competitive/README.md) replays the same five prompts through Cadence, MLX-Audio Fish and Moshi. The server now retains the caller’s request when an interruption cuts off the first phrase, without adding unheard reply text to history.

The [Phase 6.3 replay](BENCHMARK.md) completed 116 replies without memory failures or playback underruns. The median confirmed-turn delay to simulated playback was 2 ms. Median detection (57 ms) and synthesis (2.1×) missed the 50 ms and 2.2× targets.

The [Phase 6 latency replay](BENCHMARK.md) ran for 30 minutes with 116 replies, 23 interruptions, no playback underruns and zero memory failures. The median delay from turn confirmation to simulated playback dropped from 593 ms to **2 ms** (95th percentile 237 ms). Cadence often has audio buffered by confirmation. These figures exclude turn detection and speaker output latency. Worker memory peaked at 31.4 GiB. Median detection was 40 ms and synthesis ran at 2.20× real time.

For an existing Phase 6 checkout, run `python3 scripts/patch_speech.py` once and restart the engine to apply the smaller opening packets. Fresh installs include this step.

Phase 4 measured **27.6 GiB idle** across the three Fish workers. The 15-minute memory replay completed 58 background jobs with no failures, 41 ms median detection, 2.20× median synthesis and 31.0 GiB peak worker memory. The Python server and MiniLM are outside the worker totals.

In the Phase 3.5 baseline on a 128 GB M4 Max, MLX 4-bit ATD reduced the three workers’ idle footprint from 33.8 GiB to **27.5 GiB**. In the short replay the median detector time fell from 109 ms to **41 ms**, and the server canceled playback after **355 ms**. The reply synthesized at 2.01× playback speed. A 15-minute replay processed all 2,812 frames with 58 replies, 11 interruptions, 30.7 GiB peak memory and a median synthesis speed of 2.18×. See [benchmark notes](BENCHMARK.md) for comparisons and test limits.

## Verification

| Check | How to run | Output |
| --- | --- | --- |
| Microphone test | Run `node tests/test_mic.cjs` with Node.js installed. | Checks the 80 ms trigger, release, noise bursts, and microphone frame sizes. |
| Browser memory controls | Run `node tests/test_memory_ui.cjs`. | Checks review, identity, pinning and call locks with a simulated DOM. |
| Conversation tests | Run `.venv/bin/python -m unittest discover` without loading any models. | Checks delivery cues, cancellation, overlap, and listening sounds. |
| Native story continuation | With the normal server ready and idle, run `.venv/bin/python apps/macos/Tests/story.py`. | Uses private mode, synthetic speech and simulated playback to interrupt a story and check that the reply continues. |
| Native integration | With the server stopped, run `.venv/bin/python apps/macos/Tests/LocalServer.py`. | Starts a disposable server, tests the Swift client, checks busy protection and unloads the models. |
| Decoder comparison | Run `.venv/bin/python -m scripts.check_decoder` on an idle Mac with the server stopped. | Compares packet lengths, waveform error, and decoder time against full-prefix synthesis. |
| Short replay | Stop the server, then run `./start.sh --check`. | Rewrites [benchmark.json](../benchmarks/benchmark.json) with detector and simulated interruption results. |
| Early hangup | With the server stopped, run `.venv/bin/python -m scripts.check_memory --hangup`. | Checks immediate hangup, unload protection and persistence after restart with temporary memory. |
| Memory restart test | Stop the server and run `.venv/bin/python -m scripts.check_memory --timings`. | Uses a temporary database across two server lifetimes to test recall, private calls, correction, deletion and reply latency. |
| Previous conversations | With the server stopped, run `.venv/bin/python -m scripts.check_memory --conversations`. | Exercises full summaries, two calls ago, yesterday and topic recall with spoken questions and temporary data. |
| Older preference | With the server stopped, run `.venv/bin/python -m scripts.check_memory --search`. | Verifies that a spoken question can retrieve a fact outside the five-note preload. |
| Thinker comparison | With Cadence stopped, run `.venv/bin/python -m scripts.check_streaming`. | Measures time to first token after input on five synthetic clip lengths, with all four configurations. |
| Voice comparison | With Cadence stopped, run `.venv/bin/python -m scripts.check_streaming --live`. | Runs four 78-second WebSocket comparisons with disposable databases. |
| 30-minute replay | Start `./start.sh --test-memory --no-browser`, leave it idle, then run `.venv/bin/python -m benchmarks.soak` in a second terminal. | Rewrites [soak.json](../benchmarks/soak.json) with timing, queue, and reply statistics. |
| Built-in audio | Start a real call in Chrome. Listen without speaking, say “mm-hmm” during a reply, then interrupt with a new question. | Check for self-triggering, unwanted stops, and how quickly the speakers actually go quiet. |

The short replay and memory restart test use disposable memory. The 30-minute script refuses to connect to a personal server. Stop the test server and run `./start.sh` to return to personal memory.

The earlier four-backend comparison matched all 26 reference decisions. Run `.venv/bin/python -m scripts.check_atd mlx-4bit` with the server stopped to check the default detector against speech, the recorded “mm-hmm” and context resets. Real-room echo suppression and audible interruption timing require a live test.

## Troubleshooting

- **Server unavailable or models still loading.** Check the server terminal and [model status](http://127.0.0.1:8765/status). If files are missing, stop the server and rerun `./setup.sh` with internet access.
- **Call closes immediately.** End any call in another tab or wait for the replay to finish. Use the local app URL above.
- **No microphone or repeated self-interruptions.** Check Chrome’s site permission, macOS microphone access, and the selected input and output devices. Lower speaker volume and repeat the built-in audio check.
- **High memory pressure.** Run only one server or offline check at a time. The MLX 4-bit workers peaked at 29.8 GiB in a short replay. Earlier versions used about 52 GiB. The server unloads them when sampled usage reaches 72 GiB. Brief peaks can exceed that threshold. Free memory and restart the server after an unload.
