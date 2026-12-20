"""Offline replay of synthetic speech through the live call controller."""
import asyncio
import base64
import json
from pathlib import Path
import subprocess
import tempfile
import time

import numpy as np
import soundfile as sf


def question(text):
    with tempfile.TemporaryDirectory() as directory:
        file = Path(directory) / "test.aiff"
        subprocess.run(["say", "-v", "Samantha", "-o", file, text], check=True)
        return subprocess.check_output(["ffmpeg", "-v", "error", "-i", file, "-ar", "16000",
                                        "-ac", "1", "-f", "s16le", "-"])


async def check(pool):
    from src.cadence.server import Call
    task = asyncio.create_task(pool.dispatch())
    try:
        async with asyncio.timeout(300):
            while len(pool.ready) < 3:
                status = pool.status()
                if status["error"]:
                    raise RuntimeError(status["error"])
                await asyncio.sleep(.25)
        idle = pool.status()["memory"]
        samples, rate = sf.read("models/atd/examples/sample_speech.wav", dtype="float32")
        assert rate == 16000
        fixture = Path("models/atd/examples/reference_chunks_preroll4.jsonl")
        reference = [json.loads(row)["decoded"] for row in fixture.read_text().splitlines()]
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await asyncio.sleep(.6)
        inbox = pool.queues["atd"]
        inbox.put((0, None))
        matches = 0
        for index, expected in enumerate(reference):
            start = 5120 * index + (240 if index else 0)
            inbox.put((0, (samples[start:(index+1)*5120+240], False)))
            result = pool.results.get(timeout=20)
            if result[0] != "events":
                raise RuntimeError(result)
            matches += result[3] == expected
        print(f"ATD fixture {matches}/{len(reference)}")
        task = asyncio.create_task(pool.dispatch())
        call = pool.call = Call(pool)
        if not pool.testing:
            raise RuntimeError("Benchmark requires an isolated memory store")
        await pool.memory.open(call)
        if call.notes is None:
            raise RuntimeError("Memory could not start")
        first = question("Please tell me a short story about a penguin who lives in Paris.")
        second = question("Stop. What is seven times eight? Just tell me the number.")
        audio = bytearray(bytes(32000) + first)
        start = time.monotonic()
        await asyncio.sleep(.335)
        onset = None
        stopped = None
        first_audio = []
        speeds, timings, backlog = [], [], []
        played_until = 0
        peak = 0
        deadline = start + 60
        while time.monotonic() < deadline:
            size = 10240 if call.count else 10720
            chunk = bytes(audio[:size]).ljust(size, b"\0")
            del audio[:size]
            call.feed(chunk)
            peak = max(peak, pool.status()["peak"])
            if pool.failure:
                raise RuntimeError(pool.failure)
            until = start + (call.count + 1) * .32 + .015
            while time.monotonic() < until:
                try:
                    msg = await asyncio.wait_for(call.messages.get(), until-time.monotonic())
                except asyncio.TimeoutError:
                    break
                now = time.monotonic()
                kind = msg["type"]
                if kind == "tick":
                    print("Detector", msg["ms"], "ms, queued", msg["backlog"], msg["token"])
                    timings.append(msg["ms"])
                    backlog.append(msg["backlog"])
                elif kind == "speed":
                    speeds.append(msg["value"])
                elif kind == "flush" and onset and not stopped:
                    stopped = now
                    print(f"Interrupt to flush {(now-onset)*1000:.0f} ms, overlap {played_until > onset}")
                    if played_until <= onset:
                        raise RuntimeError("Audio ended before interruption")
                elif kind == "audio":
                    pcm = np.frombuffer(base64.b64decode(msg["pcm"]), dtype="<i2")
                    assert len(pcm) and np.max(np.abs(pcm)) > 50
                    played_until = max(now, played_until) + len(pcm)/44100
                    if call.first_play:
                        first_audio.append(round(1000*(now-call.ended)))
                        call.control(dict(type="playing", id=msg["id"], value=True))
                    if msg["text"]:
                        print("Synthesized", msg["text"])
                    if onset is None:
                        onset = until
                        audio = bytearray(bytes(10240) + second)
                    elif stopped and msg["text"]:
                        call.control(dict(type="heard", id=msg["id"], index=msg["index"]))
                        call.cancel()
                        async with asyncio.timeout(20):
                            while pool.memory.pending:
                                await asyncio.sleep(.05)
                        if pool.memory.failures or not pool.memory.saved:
                            raise RuntimeError("Isolated memory processing failed")
                        report = dict(memory_jobs=pool.memory.saved, atd_backend=pool.atd_backend, idle_gib=idle, atd_matches=matches, fixture_size=len(reference),
                                      detector_median_ms=float(np.median(timings)),
                                      detector_p95_ms=round(float(np.percentile(timings,95))),
                                      max_backlog=max(backlog), voice_speed=speeds,
                                      turn_to_audio_ms=first_audio, peak_worker_footprint_gib=peak,
                                      interrupt_to_flush_ms=round((stopped-onset)*1000))
                        print(json.dumps(report, indent=2))
                        Path("benchmarks/benchmark.json").write_text(json.dumps(report, indent=2) + "\n")
                        if matches != len(reference):
                            raise RuntimeError("ATD reference mismatch")
                        return
                elif kind == "error":
                    raise RuntimeError(msg)
        raise RuntimeError("No complete interruption and response within one minute")
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
