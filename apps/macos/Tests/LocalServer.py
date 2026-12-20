"""Run from the repo root with .venv/bin/python when no server is running."""
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from scripts.check_memory import URL, manage, server, status
from src.cadence.native_access import TOKEN_FILE


def unload(key, expected):
    request = urllib.request.Request(URL + "/native/unload", b"{}", {"X-Cadence-Token": key})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            code = response.status
    except urllib.error.HTTPError as exc:
        code = exc.code
    assert code == expected, code


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory, server(directory):
        assert not manage()
        unload("invalid", 403)
        key = TOKEN_FILE.read_text()
        child = subprocess.Popen(["./apps/macos/test-protocol.sh"])
        try:
            for _ in range(200):
                if status()["busy"]:
                    unload(key, 409)
                    break
                if child.poll() is not None:
                    raise RuntimeError("Swift client exited before connecting")
                time.sleep(.1)
            else:
                raise TimeoutError("Swift client never connected")
            assert child.wait(timeout=45) == 0
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait()
        for _ in range(100):
            state = status()
            if not state["busy"] and not state["jobs_pending"]:
                break
            time.sleep(.2)
        assert not state["busy"] and not state["jobs_pending"]
        assert state["jobs_processed"] and not state["memory_failures"]
        manage()
        unload(key, 200)
        for _ in range(100):
            if not TOKEN_FILE.exists():
                break
            time.sleep(.2)
        assert not TOKEN_FILE.exists()
        print("Browser memory access, native call, busy protection, and idle unloading passed.")
