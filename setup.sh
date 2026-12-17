#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
checkout() {
  if [[ ! -d "$2/.git" ]]; then
    git clone --depth 1 "$1" "$2"
  fi
  if [[ "$(git -C "$2" rev-parse HEAD)" != "$3" ]]; then
    git -C "$2" fetch --depth 1 origin "$3"
    git -C "$2" checkout --detach "$3"
  fi
}
checkout https://github.com/gafiatulin/fish-speech-mlx.git vendor/speech b0c8e534960b18cd40688a85f852a6cb56af066d
checkout https://github.com/fishaudio/fish-realtime.git vendor/realtime 77c02fe7700a3cb8cfcd1a04fc7c3d2ada083429
# Add cooperative cancellation at each codec frame in the pinned S2-Pro port.
python3 - <<'PY'
from pathlib import Path
p = Path("vendor/speech/fish_speech_mlx/generate.py")
code = p.read_text()
if "cancelled=None," not in code:
    code = code.replace("text_token_count: Optional[int] = None,", "text_token_count: Optional[int] = None,\n             cancelled=None,")
    code = code.replace("for step in range(max_new_tokens):", "for step in range(max_new_tokens):\n        if cancelled and cancelled():\n            break")
    assert "if cancelled and cancelled()" in code and "cancelled=None," in code
if "on_frames=None," not in code:
    code = code.replace("cancelled=None,", "cancelled=None, on_frames=None,")
    code = code.replace("        n_generated += 1", """        n_generated += 1
        if on_frames and (n_generated == 12 or n_generated % 36 == 0):
            on_frames(out_codes[1:, :n_generated])""")
    assert "on_frames(out_codes" in code
# Keep the first two chunks equal so the second can arrive before the
# first runs out. Increase the stride as the playback buffer fills.
code = code.replace("(n_generated == 12 or n_generated % 36 == 0)",
                    "(n_generated in (16, 32, 52) or (n_generated >= 76 and (n_generated - 76) % 28 == 0))")
p.write_text(code)
PY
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
./start.sh --check
