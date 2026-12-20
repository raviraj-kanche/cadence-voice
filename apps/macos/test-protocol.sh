#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p apps/macos/build
xcrun swiftc -swift-version 6 apps/macos/Cadence/{Audio,Engine}.swift apps/macos/Tests/ProtocolCheck.swift -o apps/macos/build/protocol-check
.venv/bin/python -c 'from benchmarks.benchmark import question; from pathlib import Path; Path("apps/macos/build/test.pcm").write_bytes(bytes(32000)+question("What is seven times eight? Please say just the number.")+bytes(32000*10))'
apps/macos/build/protocol-check
