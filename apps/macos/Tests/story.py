"""Synthetic private native call. Interrupt the story, then check that it continues."""
import asyncio
import base64
import json
from pathlib import Path
import sys
import time
from websockets.asyncio.client import connect

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from benchmarks.benchmark import question
from src.cadence.native_access import TOKEN_FILE


async def test():
    mic = bytearray(bytes(32000) + question("Tell me a story about a little dragon who is afraid of heights."))
    follow = question("Continue the story.")
    async with connect("ws://127.0.0.1:8765/call?memory=private",
                       additional_headers={"X-Cadence-Token": TOKEN_FILE.read_text()}) as ws:
        async def control(kind, **values):
            await ws.send(json.dumps(dict(type=kind, id=current, **values)))

        async def send():
            size = 10720
            while True:
                await asyncio.sleep(size/32000)
                await ws.send(bytes(mic[:size]).ljust(size, b"\0"))
                del mic[:size]
                size = 10240

        current = None
        await control("configure", voice="warm", tone="Natural", length="Standard")
        sender = asyncio.create_task(send())
        pending = []
        playing = done = resumed = False
        onset = None
        until = 0
        heard = []
        opening = []
        try:
            async with asyncio.timeout(120):
                while True:
                    msg = json.loads(await ws.recv())
                    now = time.monotonic()
                    kind = msg["type"]
                    if kind == "flush":
                        if playing:
                            assert onset and not resumed, "Unexpected playback cancellation"
                            print("Interruption after", round((now-onset)*1000), "ms", flush=True)
                            resumed = True
                        pending.clear()
                        current = msg["id"]
                        playing = done = False
                        until = 0
                    elif kind == "audio":
                        if not playing:
                            await control("playing", value=True)
                            playing = True
                        until = max(now, until) + len(base64.b64decode(msg["pcm"]))/88200
                        if msg["text"]:
                            pending.append((until, msg["index"], msg["text"]))
                    elif kind == "done":
                        done = True
                    elif kind == "error":
                        raise RuntimeError(msg["message"])
                    while pending and pending[0][0] <= now:
                        _, index, text = pending.pop(0)
                        await control("heard", index=index)
                        print("Continuation" if resumed else "Opening", len(text.split()), "words", flush=True)
                        if resumed:
                            heard.append(text)
                        else:
                            opening.append(text)
                        if not resumed and not onset:
                            onset = now
                            mic.extend(follow)
                    if playing and done and until <= now:
                        await control("playing", value=False)
                        playing = False
                        assert resumed and len(" ".join(heard).split()) >= 20, "Reply ended too soon"
                        assert heard[0].casefold() != opening[0].casefold(), "Story restarted"
                        print("Heard before interruption:", *opening)
                        print("Heard after interruption:", *heard)
                        print("Completed", len(heard), "phrases")
                        return
        finally:
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)


if __name__ == "__main__":
    asyncio.run(test())
