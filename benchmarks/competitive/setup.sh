#!/bin/bash
# Keep competitor dependencies and checkouts out of Cadence's Python environment.
set -euo pipefail
cd "$(dirname "$0")/../.."
mkdir -p vendor/competitive
cd vendor/competitive
checkout() {
    local url="$1" dir="$2" sha="$3"
    if [[ ! -d "$dir" ]]; then
        git init -q "$dir"
        git -C "$dir" fetch --depth 1 "$url" "$sha"
        git -C "$dir" checkout --detach FETCH_HEAD
    fi
    if [[ "$(git -C "$dir" rev-parse HEAD)" != "$sha" ]]; then
        echo "Unexpected revision in $dir. Preserve your checkout before retrying." >&2
        exit 1
    fi
}
checkout https://github.com/Neywa-Labs/mlx-audio.git mlx-audio 8e8c75ce77aa8111c74b056a555ab516ea3519a3
checkout https://github.com/kyutai-labs/moshi.git moshi e6a55d2722a65870ef52a6c9f6ecfc0e90f38362
for env in moshi-env fish-env; do
    [[ -x "$env/bin/python" ]] || uv venv --python 3.12 "$env"
done
uv pip install --python moshi-env/bin/python ./moshi/moshi_mlx mlx==0.26.5
uv pip install --python fish-env/bin/python ./mlx-audio mlx-lm==0.32.2 mlx==0.33.0 transformers==5.27.1 soundfile
moshi-env/bin/python - <<'PY'
from huggingface_hub import snapshot_download
snapshot_download("kyutai/moshiko-mlx-q4", revision="18e4df760a34d5977a34517d7d1580e07acbb2f1",
                  allow_patterns=["*.safetensors", "*.model"])
PY
