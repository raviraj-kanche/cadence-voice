"""Exercise the running WebSocket server with synthetic 16 kHz caller audio."""
import asyncio
import base64
import json
from pathlib import Path
import statistics
import time
import numpy as np
import urllib.request

from websockets.asyncio.client import connect
from benchmarks.benchmark import question


async def replay(seconds=1800, output="benchmarks/soak.json"):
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
        speech_latency = []
        last_speech = None
        previous = started
        scheduling_gaps = []
        played = []
        playing = False
        flush_times, contexts, summaries = [], [], 0
        replies, speeds, detector, pending, latency, memory = [], [], [], [], [], []
        interrupted = 0
        underruns = []
        until = started
        next_clip = 1
        clip = 0
        audio = bytearray()
        while True:
            now = time.monotonic()
            # Pause the synthetic clock across host suspension. Replaying missed
            # microphone frames in a burst would manufacture a detector backlog.
            gap = now - previous
            previous = now
            if gap > 1:
                scheduling_gaps.append(round(gap, 3))
                started += gap
                until += gap
                played = [(t + gap, *rest) for t, *rest in played]
            if now - started >= seconds:
                break
            if now-started >= next_clip:
                audio.extend(clips[clip])
                next_clip += 6 if clip == 2 else 18
                clip = (clip + 1) % len(clips)
            if now >= started + .335 + .32*frame:
                size = 10240 if frame else 10720
                packet = bytes(audio[:size]).ljust(size, b"\0")
                voiced = np.flatnonzero(np.abs(np.frombuffer(packet, "<i2").astype(np.int32)) > 327)
                if voiced.size:
                    last_speech = started + .32 * frame + (.015 if frame else 0) + (voiced[-1]+1)/16000
                await ws.send(packet)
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
                await ws.send(json.dumps(dict(type="flushed", id=event["id"])))
                interrupted += int(playing)
                played.clear()
                playing = False
                until = now
            elif kind == "flush_latency":
                flush_times.append(event["ms"])
            elif kind == "context":
                contexts.append(event["turns"])
                summaries += int(event["summarized"])
            elif kind == "tick":
                detector.append(event["ms"])
                pending.append(event["backlog"])
            elif kind == "speed":
                speeds.append(event["value"])
            elif kind == "latency":
                latency.append(event["ms"])
                if len(latency) % 10 == 0:
                    print("Recent latency ms", latency[-10:], "underruns", len(underruns), flush=True)
            elif kind == "audio":
                current = event["id"]
                arrival = time.monotonic()
                if replies and replies[-1] == current and arrival > until:
                    underruns.append(round((arrival-until)*1000, 1))
                if not playing:
                    playing = True
                    await ws.send(json.dumps(dict(type="playing",id=current,value=True)))
                if not replies or replies[-1] != current:
                    replies.append(current)
                    if last_speech is not None:
                        speech_latency.append(round(1000*(arrival-last_speech)))
                        last_speech = None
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
        report = dict(scheduling_gaps_s=scheduling_gaps, max_context_turns=max(contexts, default=0), replies_with_summary=summaries,
                      confirmation_to_flush_ms=flush_times, jobs_processed=info["jobs_processed"] - initial["jobs_processed"],
                      memory_failures=info["memory_failures"] - initial["memory_failures"],
                      atd_backend=info["atd_backend"], duration_s=seconds,
                      encoding={k: round(v-initial["encoding"][k], 2) for k,v in info["encoding"].items()},
                      shared_encoding=info["shared_encoding"], streaming_thinker=info["streaming_thinker"],
                      median_speech_end_to_play_ms=statistics.median(speech_latency),
                      speech_end_to_play_p95_ms=statistics.quantiles(speech_latency,n=20)[18],
                      frames_sent=frame, ticks=len(detector),
                      replies=len(replies), interrupted=interrupted,
                      playback_underruns_ms=underruns,
                      turn_to_play_p95_ms=statistics.quantiles(latency,n=20)[18],
                      median_turn_to_play_ms=statistics.median(latency),
                      median_detector_ms=statistics.median(detector),
                      detector_p95_ms=statistics.quantiles(detector,n=20)[18],
                      max_backlog=max(pending), final_backlog=pending[-1],
                      median_synthesis_speed=statistics.median(speeds),
                      peak_worker_footprint_gib=max(memory))
        print(report)
        if report["memory_failures"] or not report["jobs_processed"]:
            raise RuntimeError("Memory processing failed during the replay")
        Path(output).write_text(json.dumps(report,indent=2)+"\n")


if __name__ == "__main__":
    asyncio.run(replay())
