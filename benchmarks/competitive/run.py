"""Replay synthetic private calls without activating any audio device."""
import argparse
import asyncio
import base64
import hashlib
import json
import os
import subprocess
from pathlib import Path
import time
import urllib.request

import numpy as np

ROOT = Path("vendor/competitive")
PROMPTS = [
    (1, "What is seven times eight? Just say the number."),
    (10, "What is the capital of France? Just say the city."),
    (19, "Tell me a long story about a penguin on a boat."),
    (26, "Stop. What is two plus two? Just say the number."),
    (35, "Which animal did I ask for a story about?"),
]
SECONDS = 45


def prepare():
    from benchmarks.benchmark import question
    audio = np.zeros(16000 * SECONDS, dtype="<i2")
    for start, text in PROMPTS:
        clip = np.frombuffer(question(text), dtype="<i2")
        if len(clip) > 6 * 16000:
            raise ValueError("Synthetic voice too slow for fixed schedule")
        audio[start*16000:start*16000+len(clip)] = clip
    ROOT.mkdir(exist_ok=True, parents=True)
    audio.tofile(ROOT / "caller.pcm")


def frames_24k(caller):
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-f", "s16le", "-ar", "16000",
                                   "-ac", "1", "-i", "-", "-ar", "24000", "-f", "f32le", "-"],
                                  input=caller.tobytes())
    samples = np.frombuffer(raw, "<f4")
    # The final 40 ms of silence do not fill a whole Mimi frame.
    return samples[:len(samples)//1920*1920].reshape(-1, 1920)


async def personaplex(caller):
    """Acelogic live_server_mlx wire protocol. Never connect to a remote host."""
    from websockets.asyncio.client import connect
    frames = frames_24k(caller)
    async with connect("ws://127.0.0.1:8000/ws") as ws:
        play = Playback(24000)
        play.peak = None  # Separate server process. Client footprint is misleading.

        async def send():
            for i, frame in enumerate(frames):
                await asyncio.sleep(max(0, (i+1)*.08-play.elapsed()))
                await ws.send(frame.tobytes())

        async with asyncio.TaskGroup() as group:
            group.create_task(send())
            for _ in frames:
                packet = await asyncio.wait_for(ws.recv(), 5)
                while isinstance(packet, str):  # Periodic server statistics.
                    packet = await asyncio.wait_for(ws.recv(), 5)
                if len(packet) != 1920*4:
                    raise ValueError("Expected one float32 Mimi frame")
                play.write(np.frombuffer(packet, "<f4"))
    return play


class Playback:
    """Schedule output in wall time. Drop only unheard samples on cancellation."""
    def __init__(self, rate):
        self.rate = rate
        self.audio = np.zeros(rate * SECONDS, np.float32)
        self.events = []
        self.end = 0
        self.peak = 0
        self.start = time.monotonic()

    def elapsed(self):
        return time.monotonic() - self.start

    def write(self, samples):
        offset = max(round(self.elapsed()*self.rate), self.end)
        self.end = offset + len(samples)
        if offset < len(self.audio):
            self.audio[offset:self.end] = samples[:len(self.audio)-offset]
        return self.end / self.rate

    def flush(self):
        pos = round(self.elapsed()*self.rate)
        if self.end > pos:
            self.audio[pos:self.end] = 0
            self.events.append(round(pos/self.rate, 3))
        self.end = pos

    def sample_memory(self):
        from src.cadence.server import footprint
        self.peak = max(self.peak, footprint(os.getpid()) / 2**30)


def measure(caller, playback):
    # Two consecutive 20 ms blocks above -40 dBFS. This detects activity,
    # including backchannels, not necessarily an answer.
    blocks = playback.audio.reshape(-1, playback.rate // 50)
    active = np.mean(blocks**2, axis=1) >= 1e-4
    rows = []
    for i, (start, _) in enumerate(PROMPTS):
        limit = PROMPTS[i+1][0] if i+1 < len(PROMPTS) else SECONDS
        voiced = np.flatnonzero(np.abs(caller[start*16000:limit*16000].astype(float)) > 327)
        if not voiced.size:
            raise ValueError(f"No caller speech detected at {start}s")
        end = start + (voiced[-1]+1)/16000
        first, last = int(np.ceil(end*50)), limit*50
        overlap = bool(active[first-1])
        hits = np.flatnonzero(active[first:last-1] & active[first+1:last])
        delay = None if overlap or not hits.size else round(((first+hits[0])/50-end)*1000)
        rows.append(dict(start_s=start, end_s=round(float(end), 3), overlap=overlap,
                         activity_ms=delay, output_ms=int(active[first:last].sum()*20)))
    return rows


def status():
    with urllib.request.urlopen("http://127.0.0.1:8765/status", timeout=2) as response:
        return json.load(response)


async def cadence(caller, pause):
    from websockets.asyncio.client import connect
    from src.cadence.native_access import TOKEN_FILE
    info = status()
    if info["busy"] or len(info["ready"]) != 3 or info["error"]:
        raise RuntimeError("Cadence must be ready and idle")
    async with connect("ws://127.0.0.1:8765/call?memory=private",
                       additional_headers={"X-Cadence-Token": TOKEN_FILE.read_text()}) as ws:
        settings = dict(type="configure", voice="warm", tone="Natural", length="Standard", pause=pause)
        await ws.send(json.dumps(settings))
        play = Playback(44100)
        pending = []
        playing = False
        cursor = 0
        next_sample = 0
        while play.elapsed() < SECONDS:
            if play.elapsed() >= next_sample:
                play.peak = max(play.peak, (await asyncio.to_thread(status))["memory"])
                next_sample += 1
            stop = cursor + (5120 if cursor else 5360)
            if play.elapsed() >= stop/16000:
                await ws.send(caller[cursor:stop].tobytes())
                cursor = stop
            while pending and pending[0][0] <= play.elapsed():
                _, key, index = pending.pop(0)
                await ws.send(json.dumps(dict(type="heard", id=key, index=index)))
            if playing and play.end/play.rate <= play.elapsed():
                await ws.send(json.dumps(dict(type="playing", id=current, value=False)))
                playing = False
            try:
                msg = json.loads(await asyncio.wait_for(ws.recv(), .005))
            except asyncio.TimeoutError:
                continue
            if msg["type"] == "error":
                raise RuntimeError(msg["message"])
            if msg["type"] == "flush":
                play.flush()
                pending.clear()
                playing = False
                await ws.send(json.dumps(dict(type="flushed", id=msg["id"])))
            if msg["type"] == "audio":
                current = msg["id"]
                end = play.write(np.frombuffer(base64.b64decode(msg["pcm"]), "<i2")/32768.)
                if not playing:
                    await ws.send(json.dumps(dict(type="playing", id=current, value=True)))
                    playing = True
                if msg["text"]:
                    pending.append((end, current, msg["index"]))
                    print(round(play.elapsed(), 2), msg["text"], flush=True)
        return play


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("engine", choices=["prepare", "cadence", "neywa", "moshi", "personaplex"])
    parser.add_argument("--trial", type=int, default=1)
    parser.add_argument("--pause", choices=["Quick", "Natural", "Patient"], default="Natural")
    args = parser.parse_args()
    if args.engine == "prepare":
        return prepare()
    caller = np.fromfile(ROOT / "caller.pcm", "<i2")
    if len(caller) != SECONDS*16000:
        raise ValueError("Regenerate caller.pcm with prepare")
    if args.engine == "cadence":
        play = asyncio.run(cadence(caller, args.pause))
    elif args.engine == "personaplex":
        play = asyncio.run(personaplex(caller))
    elif args.engine == "neywa":
        from .neywa import run
        play = run(caller)
    else:
        from .moshi import run
        play = run(caller)
    report = dict(
        engine=args.engine, trial=args.trial,
        caller_sha256=hashlib.sha256(caller).hexdigest(),
        sampled_peak_gib=round(play.peak, 2) if play.peak is not None else None,
        flush_s=play.events, turns=measure(caller, play),
    )
    if not np.isfinite(play.audio).all():
        raise ValueError("Non-finite output samples")
    report["full_scale_samples"] = int(np.count_nonzero(np.abs(play.audio) >= 32767/32768))
    report["duration_s"] = round(play.elapsed(), 2)
    if args.engine == "cadence":
        report["pause"] = args.pause
    print(json.dumps(report, indent=2))
    (ROOT / f"{args.engine}-{args.trial}.json").write_text(json.dumps(report, indent=2)+"\n")


if __name__ == "__main__":
    main()
