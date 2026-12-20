"""Offline end-to-end check. Owns two server lifetimes and one temporary directory."""
import asyncio
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

from websockets.asyncio.client import connect
from benchmarks.benchmark import question

URL = "http://127.0.0.1:8765"


def status():
    with urllib.request.urlopen(URL + "/status", timeout=3) as response:
        info = json.load(response)
    assert info["test_memory"] and not info["error"], info
    return info


def manage(action="list", **kwargs):
    assert status()["test_memory"]
    body = json.dumps(dict(action=action, **kwargs)).encode()
    request = urllib.request.Request(URL+"/memory", body,
                                     {"Origin": URL, "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        return json.load(response)


@contextmanager
def server(directory, *flags):
    if not flags:
        flags = tuple(a for a in sys.argv[1:] if a in {"--shared-encoding", "--streaming-thinker",
                                                        "--no-shared-encoding", "--no-streaming-thinker"})
    with socket.socket() as test:
        if not test.connect_ex(("127.0.0.1", 8765)):
            raise RuntimeError("Stop the existing Cadence server before the memory test")
    command = """import multiprocessing as mp,sys
from pathlib import Path
from src.cadence.server import run, parse_args
mp.set_start_method('spawn')
run(parse_args(["--no-browser", *sys.argv[2:]]), Path(sys.argv[1]))
"""
    process = subprocess.Popen([sys.executable, "-c", command, directory, *flags],
                               env=dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                                        TOKENIZERS_PARALLELISM="false"))
    try:
        deadline = time.monotonic()+180
        while process.poll() is None and time.monotonic() < deadline:
            try:
                if len(status()["ready"]) == 3:
                    break
            except urllib.error.URLError:
                pass
            time.sleep(.4)
        else:
            raise RuntimeError("Test server failed to start")
        yield
    finally:
        process.terminate()
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


async def call(text, private=False, timings=None):
    mode = "private" if private else "test"
    import numpy as np
    speech = question(text)
    # The server may emit "thinking" and buffered audio together. Measure
    # from delivery of the packet containing the caller's last audible sample.
    audible = np.flatnonzero(np.abs(np.frombuffer(speech, "<i2").astype(int)) > 300)
    end_byte = 32000 + 2 * (int(audible[-1]) + 1)
    delivered = None
    samples = bytes(32000) + speech + bytes(32000*4)
    async with connect("ws://127.0.0.1:8765/call?memory="+mode, origin=URL) as ws:
        async def send():
            nonlocal delivered
            offset = 0
            while offset < len(samples):
                size = 10240 if offset else 10720
                await asyncio.sleep(size/32000)
                if offset < end_byte <= offset + size:
                    delivered = time.monotonic()
                await ws.send(samples[offset:offset+size].ljust(size, b"\0"))
                offset += size
        sender = asyncio.create_task(send())
        spoken = []
        confirmed = None
        try:
            async with asyncio.timeout(35):
                while True:
                    msg = json.loads(await ws.recv())
                    if msg["type"] == "error":
                        raise RuntimeError(msg)
                    if msg["type"] == "thinking":
                        confirmed = time.monotonic()
                    if msg["type"] == "audio" and confirmed is not None:
                        if timings is not None:
                            assert delivered is not None
                            timings.append(round(1000*(time.monotonic()-delivered)))
                        confirmed = None
                    if msg["type"] == "audio" and msg["text"]:
                        spoken.append(msg["text"])
                        await ws.send(json.dumps(dict(type="heard", id=msg["id"], index=msg["index"])))
                    if msg["type"] == "done" and spoken:
                        break
        finally:
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)
    await asyncio.sleep(.4)
    async with asyncio.timeout(20):
        while status()["jobs_pending"]:
            await asyncio.sleep(.2)
    print(text, "→", *spoken, flush=True)
    return " ".join(spoken).lower()


def check_hangup():
    """End immediately after the last word, before any reply can play."""
    from src.cadence.native_access import TOKEN_FILE

    async def speak():
        samples = bytes(32000) + question("Please remember that my favorite planet is Jupiter.")
        async with connect("ws://127.0.0.1:8765/call?memory=test", origin=URL) as ws:
            size = 10720
            while samples:
                await asyncio.sleep(size / 32000)
                await ws.send(samples[:size].ljust(size, b"\0"))
                samples, size = samples[size:], 10240

    with tempfile.TemporaryDirectory(prefix="cadence-hangup-") as directory:
        with server(directory):
            asyncio.run(speak())
            deadline = time.monotonic() + 25
            checked = False
            while time.monotonic() < deadline:
                state = status()
                if not state["busy"] and state["jobs_pending"] and not checked:
                    request = urllib.request.Request(URL+"/native/unload", b"",
                                {"X-Cadence-Token": TOKEN_FILE.read_text()})
                    try:
                        urllib.request.urlopen(request, timeout=4)
                    except urllib.error.HTTPError as exc:
                        assert exc.code == 409
                        checked = True
                    else:
                        raise AssertionError("Unloaded with pending memory")
                if not state["busy"] and not state["jobs_pending"]:
                    break
                time.sleep(.02)
            assert checked and state["jobs_saved"] == state["jobs_processed"] == 1, state
            assert state["memory_status"].startswith("Saved") and not state["memory_failures"]
        with server(directory):
            assert any(x["kind"] == "fact" and "jupiter" in x["text"].lower() for x in manage())
            print("Early hangup, shutdown protection and restart persistence passed")


def check_search():
    """A target outside the five-note preload must be found by topic."""
    from src.cadence.memory.memory_store import Store
    with tempfile.TemporaryDirectory(prefix="cadence-search-") as directory:
        store = Store(directory)
        for i, (topic, value) in enumerate((
            ("coffee", "Prefers coffee with cinnamon"),
            ("garden", "Grows tomatoes"), ("sport", "Likes tennis"),
            ("music", "Listens to jazz"), ("pet", "Has a cat named Milo"),
            ("hobby", "Plays chess"), ("travel", "Planning a trip to Japan")
        )):
            store.record(str(i), json.dumps(dict(sensitive=False, facts={topic:value})))
        assert "cinnamon" not in str(store.recall())
        assert "cinnamon" in str(store.recall("coffee preference"))
        store.db.close()
        with server(directory):
            reply = asyncio.run(call("Do you remember how I like my coffee?"))
            assert "cinnamon" in reply, reply
            print("Recall beyond the five-note preload passed")


def check_conversations():
    from src.cadence.memory.memory_store import Store
    from datetime import datetime, timedelta
    with tempfile.TemporaryDirectory(prefix="cadence-recall-") as directory:
        store = Store(directory)
        with store.db:
            store._put("summary", "older", "Discussed telescope lenses and observing Saturn.")
            yesterday = datetime.now().astimezone() - timedelta(days=1)
            store.db.execute("UPDATE memories SET created=?", (yesterday.isoformat(),))
            store._put("summary", "recent", "Discussed Homo sapiens, Neanderthals and migration out of Africa. "
                       "Reviewed fossil evidence and archaeological sites in several regions. "
                       "Compared stone tools, the changing climate, seasonal routes and coastlines. "
                       "Considered how scientists date fossils and reconstruct landscapes. "
                       "Finished by discussing the importance of protecting excavation sites.")
        store.db.close()
        with server(directory):
            for question_text, expected in (
                ("What did we talk about in our last call?", ("neanderthal", "sapiens", "africa", "migration")),
                ("What did we discuss two calls ago?", ("saturn", "telescope")),
                ("What did we talk about yesterday?", ("saturn", "telescope")),
                ("When did we talk about Neanderthals?", ("neanderthal", "sapiens", "africa", "migration")),
            ):
                reply = asyncio.run(call(question_text))
                assert any(word in reply for word in expected), reply
                if "last call" in question_text:
                    assert datetime.now().strftime("%B").lower() in reply, reply
            assert not status()["memory_failures"]
            print("Spoken chronological and topic recall passed")


def check():
    with tempfile.TemporaryDirectory(prefix="cadence-restart-") as directory:
        with server(directory):
            asyncio.run(call("Remember that I prefer black coffee."))
            entries = manage()
            print(entries, flush=True)
            assert any("black coffee" in e["text"].lower() for e in entries)
        with server(directory):
            assert entries == manage()
            reply = asyncio.run(call("How do I like my coffee?"))
            assert "black" in reply
            before = manage()
            assert next(e for e in before if e["kind"] == "fact")["mentions"] == 1
            prior_metrics = status()["encoding"]
            reply = asyncio.run(call("How do I like my coffee?", private=True))
            assert "black coffee" not in reply and manage() == before
            asyncio.run(call("Remember that my favorite planet is Jupiter.", private=True))
            assert manage() == before
            assert status()["encoding"] == prior_metrics
            asyncio.run(call("Actually I prefer my coffee with oat milk now."))
            entries = manage()
            print(entries, flush=True)
            for proposal in entries:
                if proposal["kind"] == "pending" and "oat" in proposal["text"].lower():
                    assert "black coffee" in proposal["current"].lower()
                    entries = manage("confirm", id=proposal["id"])
            assert "oat" in str(entries).lower() and "black coffee" not in str(entries).lower()
            asyncio.run(call("Forget my coffee preference."))
            assert not any(e["kind"] == "fact" and "oat" in e["text"].lower() for e in manage())
            assert not status()["memory_failures"]
            print("Restart, recall, private mode, correction and forgetting passed", flush=True)
            if "--timings" in sys.argv:
                latency_check()


def latency_check():
    normal, private = [], []
    questions = ["What is the capital of Japan?", "What is seven times eight?",
                 "What color is grass?", "Name a planet with rings.", "What is the largest ocean?"]
    for i, text in enumerate(questions):
        for hidden in (bool(i % 2), not bool(i % 2)):
            asyncio.run(call(text, private=hidden, timings=private if hidden else normal))
    assert len(normal) == len(private) == len(questions)
    print("Normal / private latency (ms)", normal, private,
          "median difference", statistics.median(normal)-statistics.median(private))


if __name__ == "__main__":
    if "--conversations" in sys.argv:
        check_conversations()
    elif "--hangup" in sys.argv:
        check_hangup()
    elif "--search" in sys.argv:
        check_search()
    else:
        check()
