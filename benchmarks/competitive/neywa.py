"""MLX-Audio compatibility for Cadence's split Thinker checkpoint."""
from concurrent.futures import ThreadPoolExecutor
import tempfile
import time
from pathlib import Path

import mlx.core as mx
from mlx_audio.sts.fish_realtime import FishSession, load_components


def load():
    # Our quantized checkpoint still stores just the audio convolutions in OIHW.
    # Use a disposable view so strict loading never rewrites the installed model.
    with tempfile.TemporaryDirectory(dir="vendor/competitive") as path:
        for source in Path("models/thinker").iterdir():
            target = Path(path) / source.name
            if source.name == "audio_encoder.safetensors":
                weights = mx.load(str(source))
                for key, value in weights.items():
                    if key.startswith("audio_encoder.conv2d") and key.endswith(".weight") and value.shape[-1] == 3:
                        weights[key] = value.transpose(0, 2, 3, 1)
                mx.save_safetensors(str(target), weights)
            elif source.is_file():
                target.symlink_to(source.resolve())
        return load_components(path, "models/atd", "models/speech")


def run(caller):
    from types import SimpleNamespace

    from mlx_audio.sts.live import _FishAudio
    from mlx_audio.utils import load_audio
    import numpy as np

    from .run import Playback

    thinker, detector, tts = load()
    rate = tts.sample_rate
    bridge = _FishAudio(rate, 0.45)
    session = FishSession(thinker, detector, tts, bridge, seed=299792458,
                          ref_audio=load_audio("voices/warm.wav", sample_rate=rate),
                          ref_text=Path("voices/warm.txt").read_text().strip())
    session.warmup()
    pcm = caller.astype(np.float32)/32768
    play = Playback(rate)
    clock = SimpleNamespace(outputBufferDacTime=0, currentTime=0, output_underflow=False)
    block = rate//100

    def render():
        for pos in range(0, len(play.audio), block):
            time.sleep(max(0, pos/rate-play.elapsed()))
            bridge.play(play.audio[pos:pos+block, None], block, clock, clock)

    with ThreadPoolExecutor(max_workers=1) as thread:
        task = thread.submit(render)
        try:
            process(session, play, pcm)
        finally:
            session.close()
        task.result()
    print("bridge underruns", bridge.underruns)
    return play


def process(session, play, pcm):
    from .run import SECONDS
    cursor = next_sample = 0
    while play.elapsed() < SECONDS:
        elapsed = play.elapsed()
        if elapsed >= next_sample:
            play.sample_memory()
            next_sample += 1
        stop = cursor + session.atd.samples_needed
        if elapsed >= stop/16000:
            playing = session.playing
            session.feed(pcm[cursor:stop])
            if playing and not session.playing:
                play.events.append(round(play.elapsed(), 3))
            cursor = stop
        elif not session.advance():
            time.sleep(.001)
