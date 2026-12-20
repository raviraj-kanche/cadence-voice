"""Turn-local streaming for the pinned Fish encoder. No MLX imports on the server."""
from dataclasses import dataclass
import time

import numpy as np

BLOCK = 16000
OVERLAP = 240  # 400-sample analysis window minus the 160-sample hop
METRICS = ("shared_hits", "shared_misses", "stream_blocks", "stream_hits",
           "stream_fallbacks", "stream_resets", "encode_ms", "tail_ms")


@dataclass
class AudioBlock:
    offset: int
    samples: np.ndarray
    history: list
    settings: dict


class FeatureSlot:
    """One request in flight. Transfer ownership to the extraction generator."""
    def __init__(self):
        self.entry = None

    def save(self, identity, pcm, features):
        self.entry = identity, pcm, features

    def take(self, identity, pcm):
        entry, self.entry = self.entry, None
        if entry and entry[0] == identity and np.array_equal(entry[1], pcm):
            return entry[2]
        return None


class IncrementalEncoder:
    """Streaming equivalent of the checkpoint's causal, sliding-window AudioEncoder."""
    def __init__(self, encoder):
        self.encoder = encoder
        self.position = 0
        self.layers = [None] * len(encoder.layers)

    def step(self, pcm, cancelled):
        import mlx.core as mx
        import mlx.nn as nn
        from audio_encoder import H, HD, D, WINDOW, apply_rope, out_len, rope_tables
        from fish_mel import log_mel

        mel = mx.array(log_mel(pcm))
        frames = mel.shape[1]
        if not 1 <= frames <= 100:
            raise ValueError("Invalid encoder block")
        if self.position and frames < 100:
            mel = mx.pad(mel, [(0, 0), (0, 100-frames)])
        enc = self.encoder
        x = enc.cnn(mel[None, ..., None].astype(enc.conv2d1.weight.dtype))[0, :out_len(frames)]
        count = len(x)
        end = self.position + count
        cos, sin = (a[self.position:] for a in rope_tables(end))
        qpos = mx.arange(self.position, end)[:, None]
        kpos = mx.arange(max(0, self.position-WINDOW), end)[None, :]
        mask = (kpos <= qpos) & (kpos >= qpos-WINDOW)
        for index, layer in enumerate(enc.layers):
            if cancelled():
                raise InterruptedError
            h = layer.self_attn_layer_norm(x)
            attn = layer.self_attn
            q = apply_rope(attn.q_proj(h).reshape(count, H, HD), cos, sin)
            k = apply_rope(attn.k_proj(h).reshape(count, H, HD), cos, sin)
            v = attn.v_proj(h).reshape(count, H, HD)
            if self.layers[index] is not None:
                prev_k, prev_v = self.layers[index]
                k = mx.concatenate([prev_k, k])
                v = mx.concatenate([prev_v, v])
            self.layers[index] = (k[-WINDOW:], v[-WINDOW:])
            out = mx.fast.scaled_dot_product_attention(
                *(a.transpose(1, 0, 2)[None] for a in (q, k, v)), scale=HD**-.5, mask=mask)
            x = x + attn.out_proj(out[0].transpose(1, 0, 2).reshape(count, D))
            x = x + layer.fc2(nn.gelu(layer.fc1(layer.final_layer_norm(x))))
        self.position = end
        features = enc.proj2(nn.gelu(enc.proj1(enc.ln_post(x))))
        mx.eval(features, self.layers)
        return features


class TurnStream:
    def __init__(self, key, encoder):
        self.key = key
        self.encoder = IncrementalEncoder(encoder)
        self.samples = []
        self.parts = []
        self.fed = 0

    def append(self, block, cancelled):
        if (block.offset != BLOCK * len(self.parts) or len(block.samples) != BLOCK + OVERLAP
                or (self.samples and not np.array_equal(self.samples[-1][-OVERLAP:], block.samples[:OVERLAP]))):
            raise ValueError("Discontinuous stream")
        start = time.perf_counter()
        self.parts.append(self.encoder.step(block.samples, cancelled))
        self.samples.append(block.samples)
        return (time.perf_counter() - start) * 1000

    def finish(self, pcm, cancelled):
        import mlx.core as mx
        offset = BLOCK * len(self.parts)
        if (not self.parts or not np.array_equal(pcm[:offset + OVERLAP],
                np.concatenate([self.samples[0]] + [x[OVERLAP:] for x in self.samples[1:]]))):
            raise ValueError("Changed audio prefix")
        # An eager/end event can arrive on the very packet completing a
        # block. A resumed turn may also have accumulated multiple blocks.
        while len(pcm) - offset >= BLOCK + OVERLAP:
            self.parts.append(self.encoder.step(pcm[offset:offset+BLOCK+OVERLAP], cancelled))
            offset += BLOCK
        tail = pcm[offset:]
        if len(tail) >= 400:
            self.parts.append(self.encoder.step(tail, cancelled))
        return mx.concatenate(self.parts)
