import argparse
import os
from src.cadence import native_access
import tempfile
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
from src.cadence.workers import DEFAULT_ATD, worker
from src.cadence.inference.thinker_stream import AudioBlock, BLOCK, OVERLAP, METRICS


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
    def __init__(self, atd_backend=DEFAULT_ATD, shared_encoding=True, streaming_thinker=True):
        self.shared_encoding = shared_encoding
        self.streaming_thinker = streaming_thinker
        self.metrics = dict.fromkeys(METRICS, 0)
        self.atd_backend = atd_backend
        self.results = mp.Queue()
        self.version = mp.Value("q", 0)
        self.detecting = mp.Event()
        self.synthesizing = mp.Event()
        self.epoch = mp.Value("q", 0)
        self.memory = None
        self.testing = False
        self.repeat_stops = self.voice_limits = 0
        self.native_key = None
        self.stopping = False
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
            args = (role, inbox, self.results, self.version, self.detecting,
                    self.atd_backend, self.epoch, self.synthesizing, self.shared_encoding)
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
        return dict(service="cadence", protocol=5, busy=self.call is not None, test_memory=self.testing,
                    memory_warning=self.memory.warning if self.memory else "",
                    last_memory_failure=self.memory.last_failure if self.memory else "",
                    repeat_stops=self.repeat_stops, voice_limits=self.voice_limits,
                    jobs_pending=self.memory.pending if self.memory else 0,
                    jobs_processed=self.memory.processed if self.memory else 0,
                    title_revision=getattr(self.memory, "title_revision", 0),
                    jobs_saved=self.memory.saved if self.memory else 0,
                    jobs_skipped=self.memory.skipped if self.memory else 0,
                    memory_status=self.memory.status if self.memory else "",
                    memory_failures=self.memory.failures if self.memory else 0,
                    shared_encoding=self.shared_encoding, streaming_thinker=self.streaming_thinker,
                    encoding=dict(self.metrics),
                    atd_backend=self.atd_backend, ready=sorted(self.ready), error=self.failure, memory=round(total, 1),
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
            elif kind == "encoding":
                self.metrics[key] += payload[0]
            elif kind == "record":
                self.memory.spawn(self.memory.record(key, payload[0]))
            elif self.call:
                try:
                    self.call.receive(kind, key, *payload)
                except Exception as exc:
                    import traceback
                    traceback.print_exc()
                    self.call.send("error", message=str(exc))


@lru_cache(maxsize=2)
def acknowledgment(name):
    path = Path(__file__).resolve().parents[2] / "voices" / (name + ".wav")
    with wave.open(str(path), "rb") as clip:
        if (clip.getnchannels(), clip.getsampwidth(), clip.getframerate()) != (1, 2, 44100):
            raise ValueError("Invalid acknowledgment audio")
        return base64.b64encode(clip.readframes(clip.getnframes())).decode()


class Call:
    def __init__(self, pool):
        self.pool = pool
        self.notes = self.memory_id = self.audio = self.command = None
        self.subjects = []
        self.memory_sessions = set()
        self.messages = asyncio.Queue()
        self.history = []
        self.rasp = 0
        self.voice = "warm"
        self.profile = {}
        self.pause = "Natural"
        self.interruptions = self.discarded = self.context_turns = 0
        self.summarized = False
        self.ack_enabled = False
        self.ack_count = 0
        self.next_ack = 0
        self.session = pool.version.value + 1
        self.frames = deque(maxlen=190)
        self.count = self.processed = 0
        self.start = 0
        self.closing = False
        self.playing = False
        self.cancel()
        for role in ("atd", "thinker"):
            pool.queues[role].put((self.session, None))

    def send(self, kind, **fields):
        self.messages.put_nowait(dict(type=kind, id=self.key, **fields))

    def finish_memory(self):
        if self.notes is not None:
            self.pool.memory.submit(self)

    def cancel(self):
        self.finish_memory()
        if hasattr(self, "key") and (getattr(self.pool, "streaming_thinker", False)
                                    or getattr(self.pool, "shared_encoding", False)):
            self.pool.queues["thinker"].put((self.key, "release"))
        self.audio = self.command = None
        self.heard = ""
        self.stream_offset = 0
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
        self.flush_start = None
        self.send("flush", interruptions=self.interruptions, discarded=self.discarded)

    def feed(self, data):
        expected = 5120 if self.count else 5360
        if len(data) != expected * 2:
            raise ValueError("Unexpected microphone frame size")
        if self.count - self.processed >= 12:
            raise RuntimeError("Turn detection fell behind by more than 3 seconds")
        pcm = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768
        self.frames.append(pcm)
        self.count += 1
        self.pool.queues["atd"].put((self.session, (pcm, self.playing, self.pause)))

    def draft(self):
        self.drafting = True
        frames = list(self.frames)
        offset = self.count - len(frames)
        pcm = np.concatenate(frames[max(0, self.start - offset):self.processed - offset])
        self.audio = pcm
        if not self.closing:
            self.generate()

    def generate(self, searched=False, prepare=False, lookup_result=None):
        request = (None if prepare else self.audio, self.history.copy())
        if self.notes is not None or self.profile:
            request += (dict(memory=self.notes, searched=searched, **self.profile),)
        if searched and self.notes is not None:
            request[2]["lookup_result"] = lookup_result
        if getattr(self.pool, "shared_encoding", False) and self.notes is not None and not prepare:
            request[2]["encoding_id"] = (self.pool.epoch.value, self.memory_id, self.key)
        self.pool.queues["thinker"].put((self.key, request))

    def stream_audio(self):
        if (not getattr(self.pool, "streaming_thinker", False) or self.closing
                or not self.listening_turn or self.drafting):
            return
        base = self.count - len(self.frames)
        if self.start < base:
            return  # Rolling window changed. Final request owns the authoritative clip.
        first = self.start - base
        frames = list(self.frames)[first:self.processed-base]
        needed = self.stream_offset + BLOCK + OVERLAP
        if sum(map(len, frames)) < needed:
            return
        # Only send the new second plus the analysis-window overlap.
        remaining = self.stream_offset
        while remaining >= len(frames[0]):
            remaining -= len(frames.pop(0))
        samples = np.concatenate(frames)[remaining:remaining+BLOCK+OVERLAP].copy()
        block = AudioBlock(self.stream_offset, samples, self.history.copy() if not self.stream_offset else [],
                           dict(memory=self.notes, **self.profile) if not self.stream_offset else {})
        self.pool.queues["thinker"].put((self.key, block))
        self.stream_offset += BLOCK

    def remember_exchange(self, answer):
        if self.command and self.command[0] == "FORGET":
            return
        if self.history and self.history[-1][0] == self.key:
            self.history.pop()
        self.history.append((self.key, answer))
        # Include one overflow turn for the Thinker to compact off the live path.
        self.history = self.history[-13:] if self.profile.get("extended", True) else self.history[-5:]

    def interrupt(self):
        # Preserve the confirmed user audio even if playback stopped before
        # the first complete phrase. Never credit generated but unheard text.
        if self.committed and not self.first_play and not self.heard:
            self.remember_exchange("")
        self.cancel()

    def turn(self, event):
        kind = event["type"]
        if kind == "turn_start":
            was_playing = self.playing
            self.interruptions += int(was_playing)
            self.discarded += int(self.drafting and not self.committed)
            self.interrupt()
            self.flush_start = time.monotonic() if was_playing else None
            if self.history and not self.closing:
                # Prepare only completed exchanges while the caller is speaking.
                self.generate(prepare=True)
            self.listening_turn = True
            self.start = max(0, event["start_ms"] // 320 - 1)
        elif kind == "resumed":
            self.discarded += int(self.drafting and not self.committed)
            self.cancel()
            self.listening_turn = True
        elif kind == "eager" and not self.drafting:
            self.draft()
        elif kind == "turn_end":
            self.listening_turn = False
            if not self.drafting:
                self.draft()
            self.committed = True
            self.ended = time.monotonic()
            if self.closing:
                self.finish_memory()
                return
            if self.command:
                self.pool.memory.spawn(self.pool.memory.command(self, self.key))
            self.send("thinking")
            for phrase, samples in self.buffer:
                self.play(phrase, samples)
            self.buffer.clear()
            self.check_done()

    async def finish_call(self):
        # Drain frames already received and let Fish confirm the final pause.
        # Never save an unconfirmed draft, or generate a new spoken reply.
        self.closing = True
        try:
            if self.notes is not None and self.count:
                async with asyncio.timeout(3):
                    for i in range(9):
                        while self.processed < self.count:
                            await asyncio.sleep(.01)
                        if self.committed or not (self.listening_turn or self.drafting):
                            break
                        if i < 8:
                            self.feed(bytes(10240))
                    if not self.committed and (self.drafting or self.listening_turn):
                        self.pool.memory.last_result = "Skipped · incomplete turn"
        except TimeoutError:
            self.pool.memory.warn("record", TimeoutError())
        finally:
            self.cancel()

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
            self.stream_audio()
            self.listen(token)
            self.send("tick", ms=round(seconds * 1000), backlog=self.count - self.processed, token=token)
            return
        if key != self.key:
            return
        if kind == "lookup" and self.notes is not None:
            self.command = payload
            if self.committed:
                self.pool.memory.spawn(self.pool.memory.command(self, self.key))
        elif kind == "repeat_stop":
            # Count current-generation events only. Private calls leave no counters.
            if self.notes is not None:
                self.pool.repeat_stops += 1
        elif kind == "phrase":
            self.pending += 1
            self.pool.queues["voice"].put((key, (payload[0], self.rasp, self.voice)))
        elif kind == "audio":
            phrase, samples, elapsed = payload
            self.voice_samples += len(samples)
            if phrase is None or phrase:
                if phrase is None:
                    if self.notes is not None:
                        self.pool.voice_limits += 1
                    phrase = ""
                self.pending -= 1
                self.send("speed", value=round(self.voice_samples / 44100 / elapsed, 2))
                self.voice_samples = 0
            if self.committed:
                self.play(phrase, samples)
            else:
                self.buffer.append((phrase, samples))
        elif kind == "context":
            self.context_turns, self.summarized = payload
            self.send("context", turns=self.context_turns, summarized=self.summarized)
        elif kind == "done":
            self.finished = True
        self.check_done()

    def configure(self, message):
        if self.count:
            raise ValueError("Settings must precede capture")
        voice = message.get("voice", "warm")
        tone = message.get("tone", "Natural")
        length = message.get("length", "Standard")
        note = message.get("instructions", "")
        expression = message.get("expression", "Expressive")
        pause = message.get("pause", "Natural")
        extended = message.get("extended", True)
        if (pause not in ("Quick", "Natural", "Patient") or
                expression not in ("Steady", "Subtle", "Expressive") or
                type(extended) is not bool or
                voice not in ("warm", "husky", "conversational") or
                tone not in ("Natural", "Gentle", "Playful", "Direct") or
                length not in ("Brief", "Standard", "Detailed") or
                not isinstance(note, str) or len(note) > 500 or "<" in note or ">" in note):
            raise ValueError("Invalid voice settings")
        self.voice = voice
        self.pause = pause
        self.profile = dict(tone=tone, instructions=note, length=length,
                            expression=expression, extended=extended)

    def control(self, message):
        kind = message["type"]
        if kind == "ack":
            self.ack_enabled = message.get("value") is True
        elif kind == "rasp" and message.get("voice") == self.voice:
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
            self.interrupt()
        elif message.get("id") == self.key:
            if kind == "flushed" and self.flush_start is not None:
                self.send("flush_latency", ms=round((time.monotonic() - self.flush_start)*1000))
                self.flush_start = None
            elif kind == "playing":
                self.playing = message["value"] is True
                if not self.playing and self.finished and not self.pending:
                    self.finish_memory()
                if self.playing and self.committed and self.first_play:
                    self.first_play = False
                    self.send("latency", ms=round((time.monotonic() - self.ended) * 1000))
            elif kind == "heard":
                index = message["index"]
                if index not in self.sent:
                    return
                answer = " ".join(self.sent[i] for i in range(index + 1))
                self.heard = answer
                self.remember_exchange(answer)


def serve(pool, no_browser=False):
    from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request, HTTPException
    from fastapi.responses import FileResponse
    from contextlib import asynccontextmanager
    import uvicorn
    import webbrowser
    import signal
    from src.cadence.memory.memory_service import routes

    @asynccontextmanager
    async def lifespan(app):
        pool.native_key = native_access.publish()
        task = asyncio.create_task(pool.dispatch())
        monitor = asyncio.create_task(pool.monitor())
        if not no_browser:
            asyncio.get_running_loop().call_later(1, webbrowser.open, "http://127.0.0.1:8765")
        try:
            yield
        finally:
            # Flush confirmed turns on a graceful stop, without indefinitely
            # blocking shutdown when the worker has failed.
            deadline = time.monotonic() + 60
            while pool.memory.pending and not pool.failure and time.monotonic() < deadline:
                await asyncio.sleep(.05)
            task.cancel()
            monitor.cancel()
            pool.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)

    routes(app, pool)

    @app.get("/")
    def home():
        return FileResponse("apps/web/index.html")

    @app.get("/mic.js")
    def worklet():
        return FileResponse("apps/web/mic.js", media_type="text/javascript")

    @app.get("/status")
    def status():
        return pool.status()

    @app.get("/native/status")
    def native_status(request: Request):
        if not native_access.native(request.headers, pool.native_key):
            raise HTTPException(403)
        return pool.status()

    @app.post("/native/unload")
    async def unload(request: Request):
        if not native_access.native(request.headers, pool.native_key):
            raise HTTPException(403)
        if pool.call or pool.stopping:
            raise HTTPException(409)
        if pool.memory.pending:
            raise HTTPException(409, "Memory is still saving. Wait before unloading.")
        pool.stopping = True
        asyncio.get_running_loop().call_later(.25, os.kill, os.getpid(), signal.SIGTERM)
        return {"stopping": True}

    @app.websocket("/call")
    async def connect(ws: WebSocket):
        native = native_access.native(ws.headers, pool.native_key)
        if not native and not native_access.browser(ws.headers):
            await ws.close()
            return
        mode = ws.query_params.get("memory", "private")
        if (mode not in ("on", "private", "test") or
                (mode == "test" and not pool.testing)):
            await ws.close()
            return
        await ws.accept()
        if pool.stopping or pool.call or len(pool.ready) != 3 or pool.failure:
            await ws.close(1013)
            return
        call = pool.call = Call(pool)

        async def sender():
            while True:
                await ws.send_json(await call.messages.get())
        task = asyncio.create_task(sender())
        try:
            if mode != "private":
                await pool.memory.open(call)
            while True:
                msg = await ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if "bytes" in msg:
                    call.feed(msg["bytes"])
                else:
                    control = json.loads(msg["text"])
                    if native and control.get("type") == "configure":
                        call.configure(control)
                        call.send("configured", text=call.voice)
                    else:
                        call.control(control)
        except WebSocketDisconnect:
            pass
        except (RuntimeError, ValueError, KeyError) as exc:
            await ws.close(1011, str(exc)[:100])
        finally:
            task.cancel()
            try:
                await call.finish_call()
            finally:
                pool.call = None
                if mode != "private":
                    pool.memory.spawn(pool.memory.title_when_idle())
                for role in ("atd", "thinker", "voice"):
                    pool.queues[role].put((0, None))

    # Uvicorn replays SIGTERM after shutdown. Unwind the caller's finally
    # blocks so SQLite, multiprocessing and disposable directories close.
    def terminate(signum, frame):
        raise SystemExit(0)

    previous = signal.signal(signal.SIGTERM, terminate)
    try:
        uvicorn.run(app, host="127.0.0.1", port=8765, access_log=False)
    finally:
        signal.signal(signal.SIGTERM, previous)
        if pool.native_key and native_access.TOKEN_FILE.exists() and native_access.TOKEN_FILE.read_text() == pool.native_key:
            native_access.TOKEN_FILE.unlink()


def run(args, test_directory=None):
    from src.cadence.memory.memory_store import HOME
    from src.cadence.memory.memory_service import Service
    import fcntl
    lock = None
    if not args.check:
        import socket
        lock = open(".cadence-native.lock", "a")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with socket.create_connection(("127.0.0.1", 8765), timeout=.3):
                raise SystemExit("Port 8765 is already in use")
        except ConnectionRefusedError:
            pass
        except BlockingIOError:
            raise SystemExit("Cadence is already running")
    pool = Pool(args.atd_backend, args.shared_encoding, args.streaming_thinker)
    pool.testing = test_directory is not None
    pool.memory = Service(pool, test_directory if pool.testing else HOME)
    try:
        pool.start()
        if args.check:
            from benchmarks.benchmark import check
            asyncio.run(check(pool))
        else:
            serve(pool, args.no_browser)
    finally:
        pool.close()
        pool.memory.db.close()
        if lock:
            lock.close()


def parse_args(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--atd-backend", choices=("torch", "mlx-bf16", "mlx-8bit", "mlx-4bit"),
                        default=DEFAULT_ATD, help="Turn detector backend (default %(default)s)")
    parser.add_argument("--shared-encoding", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--streaming-thinker", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--test-memory", action="store_true", help="Use temporary memory for offline tests")
    return parser.parse_args(argv)


if __name__ == "__main__":
    mp.set_start_method("spawn")
    args = parse_args()
    if args.test_memory or args.check:
        with tempfile.TemporaryDirectory(prefix="cadence-test-") as directory:
            run(args, Path(directory))
    else:
        run(args)
