#!/bin/bash
# Run on a Mac with the source models already downloaded on the same APFS volume.
set -euo pipefail
cd "$(dirname "$0")/../../.."
out="$PWD/apps/macos/build"
testdir=$(mktemp -d "$out/test.XXXXXX")
echo "$testdir"
export HOME="$testdir/Home with spaces"
mount="$testdir/disk"
mkdir -p "$mount" "$HOME"
hdiutil attach -readonly -nobrowse -mountpoint "$mount" "$out/Cadence.dmg"
trap 'hdiutil detach "$mount"' EXIT
installer="$mount/Install Cadence.app"
codesign --verify --strict "$installer"
res="$installer/Contents/Resources"
unzip -Z1 "$res/Runtime.zip" > "$testdir/contents"
if grep -E '(^|/)(models|\.cadence-native|\.git|__pycache__|\.venv)|sqlite|\.safetensors' "$testdir/contents"; then exit 1; fi
app="$HOME/Applications/Cadence.app"
mkdir -p "$app"
if bash "$res/install.sh"; then exit 1; fi
rmdir "$app"
root="$HOME/Library/Application Support/Cadence/Runtime"
mkdir -p "$root"
touch "$root/.installing"
cp -cR models "$root/models"
export HF_HUB_OFFLINE=1
bash "$res/install.sh"
codesign --verify --strict "$app"
plutil -extract CadencePackaged raw "$app/Contents/Info.plist" | grep -qx true
plutil -extract CFBundleShortVersionString raw "$app/Contents/Info.plist" | grep -Fxq '0.6.7'
for source in src/cadence/{features,workers,server,reply_guard}.py src/cadence/memory/{memory_store,memory_service}.py apps/web/index.html; do
  cmp "$source" "$root/$source"
done
test -x "$root/start.sh"
test -f "$root/.installed"
cmp Notice "$app/Contents/Resources/Notice"
cd "$root"
./start.sh --help >/dev/null
echo 'Installer smoke test passed'
