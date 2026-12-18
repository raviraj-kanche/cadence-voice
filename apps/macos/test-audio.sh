#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p build
xcrun swiftc -O -swift-version 6 Cadence/Audio.swift Tests/AudioCheck.swift -o build/audio-check
build/audio-check
xcrun swiftc -swift-version 6 -D PREVIEW_CHECK Cadence/*.swift Tests/SessionCheck.swift -o build/session-check
build/session-check
