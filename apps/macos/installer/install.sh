#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
resources=$PWD
base="$HOME/Library/Application Support/Cadence"
root="$base/Runtime"
dest="$HOME/Applications/Cadence.app"
export PATH="/usr/bin:/bin:/usr/sbin:/sbin"
if [[ -e "$dest" || -L "$dest" ]]; then
  echo 'Cadence already exists in ~/Applications. No changes made.'
  exit 1
fi
if [[ -e "$root" && ! -f "$root/.installing" ]]; then
  echo 'A Cadence runtime already exists. No changes made.'
  exit 1
fi
mkdir -p "$base" "$HOME/Applications"
mkdir "$base/installer.lock" || { echo 'Another installation may be running.'; exit 1; }
trap 'rmdir "$base/installer.lock"' EXIT
mkdir -p "$root"
cd "$root"
touch .installing
ditto -x -k "$resources/Runtime.zip" .
export UV_PYTHON_INSTALL_DIR="$root/python" UV_PYTHON_PREFERENCE=only-managed
export PATH="$root/tools:$PATH"
mkdir -p tools
echo 'Downloading the Python package manager…'
curl -fsSL --retry 3 https://files.pythonhosted.org/packages/b7/0b/9487d83adf5b7fd1e20ced33f78adf84cb18239c3d7e91f224cedba46c08/uv-0.9.18-py3-none-macosx_11_0_arm64.whl -o tools/uv.whl
echo 'cf33f4146fd97e94cdebe6afc5122208eea8c55b65ca4127f5a5643c9717c8b8  tools/uv.whl' | shasum -a 256 -c -
unzip -p tools/uv.whl '*/scripts/uv' > tools/uv
chmod 700 tools/uv
echo 'Preparing Python and downloading models…'
./setup.sh --installer
echo 'Verifying the model files…'
.venv/bin/python -I "$resources/verify.py"
ditto -x -k "$resources/Cadence.zip" .
codesign --verify --strict Cadence.app
[[ ! -e "$dest" && ! -L "$dest" ]]
mv -n Cadence.app "$dest"
[[ ! -e Cadence.app ]]
mv .installing .installed
