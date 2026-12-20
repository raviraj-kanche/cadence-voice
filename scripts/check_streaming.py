"""Isolated MLX comparison. Stop the live server first. No personal memory or audio."""
from collections import Counter
import socket
import statistics
import time

import numpy as np

from benchmarks.benchmark import question
from src.cadence.inference.thinker_stream import AudioBlock, BLOCK, OVERLAP
from src.cadence.workers import Thinker


def sample(seconds):
    # Keep the actual question at the end of identical, exactly sized inputs.
    prompt = "Two plus two?" if seconds == 1 else "What is the capital of France? Answer with one word."
    tail = np.frombuffer(question(prompt), "<i2")
    filler = np.frombuffer(question("For the next question please listen closely to all the details before answering."), "<i2")
    length = seconds * BLOCK
    pcm = np.zeros(length, np.float32)
    if seconds >= 10:
        pcm[:-len(tail)-3200] = np.resize(filler, length-len(tail)-3200)
    pcm[-len(tail):] = tail[-length:]
    return pcm / 32768


def compare():
    with socket.socket() as sock:
        if sock.connect_ex(("127.0.0.1", 8765)) == 0:
            raise RuntimeError("Stop Cadence before loading the standalone Thinker")
    engine = Thinker()
    mx = engine.mx
    counts = Counter()

    def metric(name, value=1):
        counts[name] += value

    engine.metric = metric
    original = engine._tokens
    timings = []
    def timed(*args, **kwargs):
        for token in original(*args, **kwargs):
            if not timings:
                timings.append((time.perf_counter()-start)*1000)
            yield token
    engine._tokens = timed
    idle = lambda: False
    clips = {s:sample(s) for s in (1,5,10,20,45)}
    reference = {}
    for shared, streaming in [(False,False),(True,False),(False,True),(True,True)]:
        engine.shared = shared
        counts.clear()
        long = []
        for key, pcm in clips.items():
            engine.reset_context()
            identity = (0, "test", key)
            if streaming:
                for i in range(0, len(pcm)-BLOCK-OVERLAP+1, BLOCK):
                    engine.stream_block(key, AudioBlock(i, pcm[i:i+BLOCK+OVERLAP], [], dict(memory=[])), idle)
            mx.random.seed(17)
            timings.clear()
            start = time.perf_counter()
            answer = " ".join(map(str, engine.reply(key, pcm, [], idle, limit=32, memory=[], encoding_id=identity)))
            if key >= 10:
                long.append(timings[0])
            features = engine.history[key]
            vec = np.asarray(features.astype(mx.float32)).ravel()
            ref = reference.setdefault(key, vec)
            cosine = float(vec@ref / (np.linalg.norm(vec)*np.linalg.norm(ref)))
            print(shared, streaming, key, round(timings[0],1), round(cosine,5), answer, flush=True)
            assert cosine > .99, "streaming features diverged"
            assert ("paris" in answer.lower() if key > 1 else
                    ("four" in answer.lower() or "4" in answer)), answer
            if shared:
                assert engine.slot.take(identity, pcm) is features
            else:
                next(engine.extract(pcm, []))
        print("Median long first token ms", statistics.median(long), dict(counts), flush=True)


def compare_live():
    import asyncio
    import tempfile
    from pathlib import Path
    from scripts.check_memory import server, status
    from benchmarks.soak import replay
    for flags in (("--no-shared-encoding", "--no-streaming-thinker"),
                  ("--shared-encoding", "--no-streaming-thinker"),
                  ("--no-shared-encoding", "--streaming-thinker"), ("--shared-encoding", "--streaming-thinker")):
        with tempfile.TemporaryDirectory() as directory, server(directory, *flags):
            print("Testing", flags, status()["memory"], flush=True)
            asyncio.run(replay(78, Path(directory) / "short.json"))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    if parser.parse_args().live:
        compare_live()
    else:
        compare()
