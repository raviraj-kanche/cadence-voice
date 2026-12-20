"""Per-launch, owner-only local credential. Never returned by HTTP."""
import os
import secrets
from pathlib import Path

TOKEN_FILE = Path(__file__).resolve().parents[2] / ".cadence-native"


def publish():
    key = secrets.token_hex(32)
    temp = TOKEN_FILE.with_suffix("." + secrets.token_hex(8))
    with os.fdopen(os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
        file.write(key)
    os.replace(temp, TOKEN_FILE)
    return key


def native(headers, key):
    return bool(key and not headers.get("origin") and
                secrets.compare_digest(headers.get("x-cadence-token", "").encode(), key.encode()))


def browser(headers):
    host = headers.get("host")
    return host in ("localhost:8765", "127.0.0.1:8765") and headers.get("origin") == "http://" + host
