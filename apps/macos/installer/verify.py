"""Check all pinned model files, including Python modules, before first launch."""
import hashlib
from pathlib import Path

manifest = Path(__file__).with_name("models.sha256")
for line in manifest.read_text().splitlines():
    expected, path = line.split("  ", 1)
    print(f"Verifying {path}", flush=True)
    with open(path, "rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != expected:
            raise SystemExit(f"Unexpected contents in {path}. Installation stopped.")
