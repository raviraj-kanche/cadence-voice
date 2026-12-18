#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
xcodebuild -project Cadence.xcodeproj -scheme Cadence -configuration Release -derivedDataPath "$PWD/build" build
app="$PWD/build/Build/Products/Release/Cadence.app"
codesign --verify --strict "$app"
if [[ ${1:-} == --install ]]; then
  dest="$HOME/Applications/Cadence.app"
  if pgrep -x Cadence >/dev/null; then echo 'Quit Cadence before installing.'; exit 1; fi
  mkdir -p "$HOME/Applications"
  if [[ -e $dest ]]; then
    [[ $(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$dest/Contents/Info.plist") == local.cadence.voice ]] || exit 1
    mv "$dest" "$HOME/Applications/Cadence-backup-$(date +%s).app.disabled"
  fi
  ditto "$app" "$dest"
  codesign --verify --strict "$dest"
fi
