"""Moshiko Q4 local model with synchronous Mimi encoding and decoding."""
from pathlib import Path
import time

from huggingface_hub import snapshot_download
import mlx.core as mx
import mlx.nn as nn
from moshi_mlx import models, utils
import numpy as np
import rustymimi
import sentencepiece

from .run import Playback, frames_24k


def run(caller):
    weights = Path(snapshot_download("kyutai/moshiko-mlx-q4", local_files_only=True,
                                     revision="18e4df760a34d5977a34517d7d1580e07acbb2f1"))
    mx.random.seed(299792458)
    model = models.Lm(models.config_v0_1())
    model.set_dtype(mx.bfloat16)
    nn.quantize(model, bits=4, group_size=32)
    model.load_weights(str(weights / "model.q4.safetensors"), strict=True)
    model.warmup()
    mimi = rustymimi.Tokenizer(str(weights / "tokenizer-e351c8d8-checkpoint125.safetensors"), num_codebooks=8)
    tokenizer = sentencepiece.SentencePieceProcessor(str(weights / "tokenizer_spm_32k_3.model"))
    frames = frames_24k(caller)
    generator = models.LmGen(model=model, max_steps=len(frames)+5, text_sampler=utils.Sampler(),
                             audio_sampler=utils.Sampler(), check=False)
    play = Playback(24000)
    for i, frame in enumerate(frames):
        time.sleep(max(0, (i+1)*.08-play.elapsed()))
        tokens = mimi.encode_step(frame.copy()[None, None, :])
        word = generator.step(mx.array(tokens)[0].T[:, :8])[0].item()
        if word not in (0, 3):
            print(round(play.elapsed(), 2), tokenizer.id_to_piece(word), flush=True)
        codes = generator.last_audio_tokens()
        if codes is not None:
            play.write(mimi.decode_step(np.asarray(codes[:, :, None], dtype=np.uint32)).reshape(-1))
        if i % 12 == 0:
            play.sample_memory()
    print("wall seconds", round(play.elapsed(), 3))
    return play
