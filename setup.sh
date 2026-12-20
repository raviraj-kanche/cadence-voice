#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
packaged=no
if [[ ${1:-} == --installer ]]; then
  packaged=yes
  export PATH="$PWD/.venv/bin:$PATH"
  uv venv --allow-existing --python 3.12 .venv
fi
checkout() {
  if [[ $packaged == yes ]]; then
    local archive="$2.tar.gz"
    mkdir -p "$2"
    local repo=${1#https://github.com/}
    curl -fsSL --retry 3 "https://codeload.github.com/${repo%.git}/tar.gz/$3" -o "$archive"
    echo "$4  $archive" | shasum -a 256 -c -
    tar -xzf "$archive" --strip-components 1 -C "$2"
    return
  fi
  if [[ ! -d "$2/.git" ]]; then
    git clone --depth 1 "$1" "$2"
  fi
  if [[ "$(git -C "$2" rev-parse HEAD)" != "$3" ]]; then
    git -C "$2" fetch --depth 1 origin "$3"
    git -C "$2" checkout --detach "$3"
  fi
}
checkout https://github.com/gafiatulin/fish-speech-mlx.git vendor/speech b0c8e534960b18cd40688a85f852a6cb56af066d cb387097313eba3558d90f97f06809475b13daa47dd2b853f8ae77925d7e7d10
checkout https://github.com/fishaudio/fish-realtime.git vendor/realtime 77c02fe7700a3cb8cfcd1a04fc7c3d2ada083429 04533c2ea50d2df8830039990d75d899d73733c36bdbb4889d7565e5c9612cdd
# Add cooperative cancellation at each codec frame in the pinned S2-Pro port.
python3 scripts/patch_speech.py
[[ -x .venv/bin/python ]] || uv venv --python 3.12 .venv
[[ -x .atd/bin/python ]] || uv venv --python 3.12 .atd
uv pip install --python .venv/bin/python 'mlx==0.32.4' 'mlx-lm==0.32.2' 'transformers==5.19.0' -e ./vendor/speech fastapi uvicorn websockets scipy soundfile
hf download fishaudio/realtime1-mini-atd --revision 86d58f08907d3c9f304eff936109f586516fb2d2 --local-dir models/atd
uv pip install --python .atd/bin/python torch==2.15.0 numpy soundfile scipy safetensors transformers==5.19.0
hf download mlx-community/all-MiniLM-L6-v2-4bit --revision 128ca2da88d925829a17fb5ddfdc86b42eb58fb2 --exclude "*.py" --local-dir models/memory
hf download pratikgx/realtime1-mini-thinker-mlx-4bit --revision 43cd3f7efb4755a8f60a74d754e295e459ca756d --exclude '__pycache__/*' --local-dir models/thinker
hf download mlx-community/fish-audio-s2-pro-bf16 --revision eccd57bf5c1ebc13cb2f993df867f4e49931a36a --local-dir models/speech
# Verify the pinned MLX audio front end before loading the three workers.
test -f models/thinker/audio_encoder.py
test -f models/thinker/fish_mel.py
if [[ $packaged == yes ]]; then
  .venv/bin/python -c 'import src.cadence.server, fish_speech_mlx, fastapi, uvicorn, soundfile, mlx.core'
  .atd/bin/python -c 'import torch, transformers'
else
  ./start.sh --check
fi
