import argparse
import asyncio
import ctypes
import base64
import wave
from functools import lru_cache
from pathlib import Path
from collections import deque
import json
import multiprocessing as mp
import site
import queue
import sys
import time

# multiprocessing.spawn inherits the parent's search path even with a
# separate Python executable. Use the selected worker's own packages.
if __name__ == "__mp_main__":
    sys.path = [p for p in sys.path if not p.endswith("/site-packages")]
    for directory in site.getsitepackages():
        site.addsitedir(directory)
import numpy as np
from workers import DEFAULT_ATD, worker


class Usage(ctypes.Structure):
    # macOS sys/resource.h, rusage_info_v0
    _fields_ = [("uuid", ctypes.c_ubyte * 16)] + [
        (name, ctypes.c_uint64) for name in (
            "user", "system", "wakeups", "interrupts", "pageins", "wired",
            "resident", "footprint", "start", "exit")
    ]


proc_pid_rusage = ctypes.CDLL(None, use_errno=True).proc_pid_rusage
proc_pid_rusage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.POINTER(Usage)]


def footprint(pid):
    usage = Usage()
    if proc_pid_rusage(pid, 0, ctypes.byref(usage)):
        raise OSError(ctypes.get_errno(), "Unable to measure worker footprint")
    return usage.footprint


class Pool:
    def __init__(self, atd_backend=DEFAULT_ATD):
        self.atd_backend = atd_backend
        self.results = mp.Queue()
        self.version = mp.Value("q", 0)
        self.detecting = mp.Event()
        self.queues = {}
        self.processes = {}
        self.ready = set()
        self.failure = ""
        self.call = None
        self.closed = False
        self.peak = 0

    def start(self):
        for role in ("atd", "thinker", "voice"):
            torch_worker = role == "atd" and self.atd_backend == "torch"
            mp.set_executable(".atd/bin/python" if torch_worker else sys.executable)
            inbox = self.queues[role] = mp.Queue()
            args = (role, inbox, self.results, self.version, self.detecting, self.atd_backend)
            process = mp.Process(target=worker, args=args, daemon=True)
            process.start()
            self.processes[role] = process
        mp.set_executable(sys.executable)

    def close(self):
        if self.closed:
            return
        self.closed = True
        for inbox in self.queues.values():
            inbox.cancel_join_thread()
        for process in self.processes.values():
            if process.is_alive():
                process.terminate()
            process.join(timeout=3)
            if process.is_alive():
                process.kill()
                process.join(timeout=2)

    def status(self):
        sizes = {}
        for name, process in self.processes.items():
            try:
                sizes[name] = footprint(process.pid) if process.is_alive() else 0
            except OSError:
                sizes[name] = 0
            if not sizes[name] and not self.failure:
                self.failure = f"{name} unavailable. Check the terminal and restart."
        total = sum(sizes.values()) / 1024**3
        self.peak = max(total, self.peak)
        if total >= 72:
            self.failure = "Worker memory reached 72 GiB. Models unloaded. Restart the server."
        return dict(atd_backend=self.atd_backend, ready=sorted(self.ready), error=self.failure, memory=round(total, 1),
                    peak=round(self.peak, 1), workers={k: round(v/1024**3, 1) for k,v in sizes.items()})

    async def monitor(self):
        while not self.closed:
            if self.status()["error"]:
                if self.call:
                    self.call.send("error", message=self.failure)
                self.ready.clear()
                self.close()
                return
            await asyncio.sleep(.5)

    async def dispatch(self):
        while True:
            try:
                event = await asyncio.to_thread(self.results.get, True, 0.5)
            except queue.Empty:
                continue
            kind, key, *payload = event
            if kind == "ready":
                print(key, "ready")
                self.ready.add(key)
            elif kind == "error":
                print(payload[0])
                self.failure = f"{key} failed. Check the terminal and restart."
            elif self.call:
                try:
                    self.call.receive(kind, key, *payload)
                except Exception as exc:
                    import traceback
                    traceback.print_exc()
                    self.call.send("error", message=str(exc))


@lru_cache(maxsize=2)
def acknowledgment(name):
    path = Path(__file__).parent / "voices" / (name + ".wav")
    with wave.open(str(path), "rb") as clip:
        if (clip.getnchannels(), clip.getsampwidth(), clip.getframerate()) != (1, 2, 44100):
            raise ValueError("Invalid acknowledgment audio")
        return base64.b64encode(clip.readframes(clip.getnframes())).decode()


class Call:
    def __init__(self, pool):
        self.pool = pool
        self.messages = asyncio.Queue()
        self.history = []
        self.rasp = 0
        self.ack_enabled = False
        self.ack_count = 0
        self.next_ack = 0
        self.session = pool.version.value + 1
        self.frames = deque(maxlen=190)
        self.count = self.processed = 0
        self.start = 0
        self.playing = False
        self.cancel()
        for role in ("atd", "thinker"):
            pool.queues[role].put((self.session, None))

    def send(self, kind, **fields):
        self.messages.put_nowait(dict(type=kind, id=self.key, **fields))

    def cancel(self):
        self.listening_turn = False
        self.voiced_ticks = 0
        self.last_voiced = False
        self.pool.version.value += 1
        self.key = self.pool.version.value
        self.drafting = self.committed = self.playing = False
        self.buffer = []
        self.sent = {}
        self.pending = 0
        self.voice_samples = 0
        self.finished = False
        self.first_play = True
        self.send("flush")

    def feed(self, data):
        expected = 5120 if self.count else 5360
        if len(data) != expected * 2:
            raise ValueError("Unexpected microphone frame size")
        if self.count - self.processed >= 12:
            raise RuntimeError("Turn detection fell behind by more than 3 seconds")
        pcm = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768
        self.frames.append(pcm)
        self.count += 1
        self.pool.queues["atd"].put((self.session, (pcm, self.playing)))

    def draft(self):
        self.drafting = True
        frames = list(self.frames)
        offset = self.count - len(frames)
        pcm = np.concatenate(frames[max(0, self.start - offset):self.processed - offset])
        self.pool.queues["thinker"].put((self.key, (pcm, self.history.copy())))

    def turn(self, event):
        kind = event["type"]
        if kind == "turn_start":
            self.cancel()
            self.listening_turn = True
            self.start = max(0, event["start_ms"] // 320 - 1)
        elif kind == "interrupt" and self.playing:
            self.cancel()
        elif kind == "resumed":
            self.cancel()
        elif kind == "eager" and not self.drafting:
            self.draft()
        elif kind == "turn_end":
            self.listening_turn = False
            if not self.drafting:
                self.draft()
            self.committed = True
            self.ended = time.monotonic()
            self.send("thinking")
            for phrase, samples in self.buffer:
                self.play(phrase, samples)
            self.buffer.clear()
            self.check_done()

    def listen(self, token):
        # Only in a brief pause inside an open turn, never at an eager boundary.
        if not self.listening_turn or self.drafting or self.playing:
            return
        voiced = token in ("<|background_user_speak|>", "<|user_turn_taken|>")
        self.voiced_ticks += int(voiced)
        if (self.ack_enabled and self.voiced_ticks >= 18 and self.last_voiced
                and token == "<|background_user_silent|>" and self.processed >= self.next_ack
                and self.processed == self.count):
            clip = ("mm-hmm", "uh-huh")[self.ack_count % 2]
            self.send("ack", pcm=acknowledgment(clip))
            self.ack_count += 1
            self.next_ack = self.processed + 94  # about 30 seconds
            self.listening_turn = False
        self.last_voiced = voiced

    def play(self, phrase, samples):
        index = len(self.sent)
        if phrase:
            self.sent[index] = phrase
        pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
        self.send("audio", index=index, text=phrase, pcm=base64.b64encode(pcm).decode())

    def check_done(self):
        if self.committed and self.finished and self.pending == 0:
            self.send("done")

    def receive(self, kind, key, *payload):
        if kind == "events":
            if key != self.session:
                return
            events, token, seconds = payload
            self.processed += 1
            for event in events:
                self.turn(event)
            self.listen(token)
            self.send("tick", ms=round(seconds * 1000), backlog=self.count - self.processed, token=token)
            return
        if key != self.key:
            return
        if kind == "phrase":
            self.pending += 1
            self.pool.queues["voice"].put((key, (payload[0], self.rasp)))
        elif kind == "audio":
            phrase, samples, elapsed = payload
            self.voice_samples += len(samples)
            if phrase:
                self.pending -= 1
                self.send("speed", value=round(self.voice_samples / 44100 / elapsed, 2))
                self.voice_samples = 0
            if self.committed:
                self.play(phrase, samples)
            else:
                self.buffer.append((phrase, samples))
        elif kind == "done":
            self.finished = True
        self.check_done()

    def control(self, message):
        kind = message["type"]
        if kind == "ack":
            self.ack_enabled = message.get("value") is True
        elif kind == "rasp" and message.get("voice") == "warm":
            value = message.get("value")
            if type(value) is int and 0 <= value <= 100:
                self.rasp = value
        elif kind == "clear":
            self.history.clear()
            self.cancel()
            self.session = self.key
            self.frames.clear()
            self.count = self.processed = 0
            self.next_ack = 0
            for role in ("atd", "thinker", "voice"):
                self.pool.queues[role].put((self.session, None))
        elif kind == "stop":
            self.cancel()
        elif message.get("id") == self.key:
            if kind == "playing":
                self.playing = message["value"] is True
                if self.playing and self.committed and self.first_play:
                    self.first_play = False
                    self.send("latency", ms=round((time.monotonic() - self.ended) * 1000))
            elif kind == "heard":
                index = message["index"]
                if index not in self.sent:
                    return
                answer = " ".join(self.sent[i] for i in range(index + 1))
                if self.history and self.history[-1][0] == self.key:
                    self.history.pop()
                self.history.append((self.key, answer))
                self.history = self.history[-5:]


def serve(pool, no_browser=False):
    from fastapi import FastAPI, WebSocket, WebSocketDisconnect
    from fastapi.responses import FileResponse
    from contextlib import asynccontextmanager
    import uvicorn
    import webbrowser

    @asynccontextmanager
    async def lifespan(app):
        task = asyncio.create_task(pool.dispatch())
        monitor = asyncio.create_task(pool.monitor())
        if not no_browser:
            asyncio.get_running_loop().call_later(1, webbrowser.open, "http://127.0.0.1:8765")
        try:
            yield
        finally:
            task.cancel()
            monitor.cancel()
            pool.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)

    @app.get("/")
    def home():
        return FileResponse("index.html")

    @app.get("/mic.js")
    def worklet():
        return FileResponse("mic.js", media_type="text/javascript")

    @app.get("/status")
    def status():
        return pool.status()

    @app.websocket("/call")
    async def connect(ws: WebSocket):
        if ws.headers.get("origin") not in ("http://127.0.0.1:8765", "http://localhost:8765"):
            await ws.close()
            return
        await ws.accept()
        if pool.call or len(pool.ready) != 3 or pool.failure:
            await ws.close(1013)
            return
        call = pool.call = Call(pool)

        async def sender():
            while True:
                await ws.send_json(await call.messages.get())
        task = asyncio.create_task(sender())
        try:
            while True:
                msg = await ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if "bytes" in msg:
                    call.feed(msg["bytes"])
                else:
                    call.control(json.loads(msg["text"]))
        except WebSocketDisconnect:
            pass
        except (RuntimeError, ValueError, KeyError) as exc:
            await ws.close(1011, str(exc)[:100])
        finally:
            task.cancel()
            call.cancel()
            pool.call = None
            for role in ("atd", "thinker", "voice"):
                pool.queues[role].put((0, None))

    uvicorn.run(app, host="127.0.0.1", port=8765, access_log=False)


if __name__ == "__main__":
    mp.set_start_method("spawn")
    parser = argparse.ArgumentParser()
    parser.add_argument("--atd-backend", choices=("torch", "mlx-bf16", "mlx-8bit", "mlx-4bit"),
                        default=DEFAULT_ATD, help="Turn detector backend (default %(default)s)")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    pool = Pool(args.atd_backend)
    try:
        pool.start()
        if args.check:
            from benchmark import check
            asyncio.run(check(pool))
        else:
            serve(pool, args.no_browser)
    finally:
        pool.close()
