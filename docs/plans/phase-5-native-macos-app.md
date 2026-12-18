# Phase 5 — Cadence native macOS application

Build a local Swift 6, SwiftUI desktop application for macOS 15 using Xcode 16.2. Preserve the existing three Fish models, MLX inference, warm voice, MiniLM, local SQLite memory and browser fallback. Use the December 17 Cadence mockup as the visual reference.

## Interface

- Resizable 1100 × 760 window, native translucent sidebar, light and dark appearances, graphite backdrop and mint, cyan and lavender waveform. Use SF Symbols, keyboard navigation, VoiceOver labels and reduced motion.
- Voice Call includes the warm voice selector, idle, listening, thinking, speaking and muted states, timer, privacy switch, mute, stop reply, end call, latest reply, copy and expandable history.
- Memory lists and filters saved notes and summaries, shows dates and supports editing and confirmed deletion. Hide it during private calls. Show five recent summaries in the sidebar.
- Models displays worker readiness, memory, pressure and conversation performance. Load, unload and restart the entire engine, with a choice of ATD backend.
- Settings covers login, menu bar visibility, auto-load, appearance, voices, rasp, previews, acknowledgments, tone, reply length, instructions, audio devices and privacy.
- Share one session with a compact menu bar interface and a movable 360 × 160 floating panel. Option-Space reveals the panel by default. Only an explicit call or audio test can activate capture. Preserve calls when the window closes.

## Engine and audio

Launch the local backend without Chrome, reuse compatible instances, prevent duplicate loads and release only app-owned workers on quit. Authenticate native access to status, memory and call endpoints while preserving browser origin checks. Keep all services on loopback.

Use AVAudioEngine voice processing and AVAudioConverter. Send mono 16 kHz PCM with 5,360 samples initially and 5,120 thereafter. Play 44.1 kHz audio, duck on speech onset, clear canceled audio immediately, acknowledge only played phrases and release the microphone on hangup.

## Delivery

1. Checkpoint Phase 4 as pre-phase-5.
2. Build the Xcode project, app icon, navigation and native window.
3. Integrate backend management, WebSocket and audio.
4. Complete waveform, memory, settings, model controls, menu bar and shortcut.
5. Validate, package Cadence.app locally and document installation and rollback. Keep existing Python environments and models outside the bundle. Defer public distribution, notarization, automatic downloads, wake words and Swift inference.

## Acceptance

Test startup, shutdown, duplicate prevention, memory isolation, sleep, permissions, device changes, interruption, built-in speaker echo suppression, accessibility and browser compatibility. Repeat the 15-minute synthetic benchmark and a 30-minute native audio test. Target idle workers under 29 GiB, peak under 33 GiB, app under 250 MB, median detector under 50 ms, playback under 300 ms, synthesis at least 2×, interruption under 400 ms and 60 fps active visualization.
