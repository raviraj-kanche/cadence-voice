"""Exercise the running WebSocket server with synthetic 16 kHz caller audio."""
import asyncio
import base64
import json
from pathlib import Path
import statistics
import time
import urllib.request

from websockets.asyncio.client import connect
from benchmark import question


async def replay(seconds=900):
    with urllib.request.urlopen("http://127.0.0.1:8765/status") as status:
        initial = json.load(status)
        if not initial.get("test_memory"):
            raise RuntimeError("Start with ./start.sh --test-memory to isolate synthetic calls")
    clips = [question(text) for text in (
        "Tell me one interesting fact about the ocean.",
        "What is the name of the largest ocean?",
        "Please count slowly from one to ten.",
        "Stop. What is the capital of France?",
        "What country did I just mention?",
    )]
    async with connect("ws://127.0.0.1:8765/call?memory=test", origin="http://127.0.0.1:8765") as ws:
        started = time.monotonic()
        frame = 0
        played = []
        playing = False
        replies, speeds, detector, pending, latency, memory = [], [], [], [], [], []
        interrupted = 0
        until = started
        next_clip = 1
        clip = 0
        audio = bytearray()
        while time.monotonic() - started < seconds:
            now = time.monotonic()
            if now-started >= next_clip:
                audio.extend(clips[clip])
                next_clip += 6 if clip == 2 else 18
                clip = (clip + 1) % len(clips)
            if now >= started + .335 + .32*frame:
                size = 10240 if frame else 10720
                await ws.send(bytes(audio[:size]).ljust(size, b"\0"))
                del audio[:size]
                frame += 1
                if frame % 100 == 1:
                    with urllib.request.urlopen("http://127.0.0.1:8765/status") as status:
                        memory.append(json.load(status)["peak"])
                    print(round(now-started), "s", len(replies), "replies", memory[-1], "GiB peak",flush=True)
            while played and played[0][0] <= now:
                _, key, index, text = played.pop(0)
                await ws.send(json.dumps(dict(type="heard",id=key,index=index)))
                print(text, flush=True)
            if playing and now >= until:
                playing = False
                await ws.send(json.dumps(dict(type="playing", id=current, value=False)))
            try:
                event = json.loads(await asyncio.wait_for(ws.recv(), .02))
            except asyncio.TimeoutError:
                continue
            kind = event["type"]
            if kind == "error":
                raise RuntimeError(event["message"])
            if kind == "flush":
                interrupted += int(playing)
                played.clear()
                playing = False
                until = now
            elif kind == "tick":
                detector.append(event["ms"])
                pending.append(event["backlog"])
            elif kind == "speed":
                speeds.append(event["value"])
            elif kind == "latency":
                latency.append(event["ms"])
            elif kind == "audio":
                current = event["id"]
                if not playing:
                    playing = True
                    await ws.send(json.dumps(dict(type="playing",id=current,value=True)))
                if not replies or replies[-1] != current:
                    replies.append(current)
                until = max(until,time.monotonic()) + len(base64.b64decode(event["pcm"]))/88200
                if event["text"]:
                    played.append((until,current,event["index"],event["text"]))
        # Give the final frame a chance to finish when sent near the deadline.
        async with asyncio.timeout(5):
            while len(detector) < frame:
                event = json.loads(await ws.recv())
                if event["type"] == "error":
                    raise RuntimeError(event["message"])
                if event["type"] == "tick":
                    detector.append(event["ms"])
                    pending.append(event["backlog"])
        await ws.close()
        # The last confirmed turn may be submitted by the disconnect handler.
        async with asyncio.timeout(30):
            while True:
                await asyncio.sleep(.25)
                with urllib.request.urlopen("http://127.0.0.1:8765/status", timeout=3) as status:
                    info = json.load(status)
                if not info["jobs_pending"]:
                    break
        memory.append(info["peak"])
        report = dict(jobs_processed=info["jobs_processed"] - initial["jobs_processed"],
                      memory_failures=info["memory_failures"] - initial["memory_failures"],
                      atd_backend=info["atd_backend"], duration_s=seconds,
                      frames_sent=frame, ticks=len(detector),
                      replies=len(replies), interrupted=interrupted,
                      median_turn_to_play_ms=statistics.median(latency),
                      median_detector_ms=statistics.median(detector),
                      detector_p95_ms=statistics.quantiles(detector,n=20)[18],
                      max_backlog=max(pending), final_backlog=pending[-1],
                      median_synthesis_speed=statistics.median(speeds),
                      peak_worker_footprint_gib=max(memory))
        print(report)
        if report["memory_failures"] or not report["jobs_processed"]:
            raise RuntimeError("Memory processing failed during the replay")
        Path("soak.json").write_text(json.dumps(report,indent=2)+"\n")


if __name__ == "__main__":
    asyncio.run(replay())
