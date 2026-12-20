"""Inference for the pinned all-MiniLM-L6-v2 MLX affine 4-bit BERT checkpoint."""
from pathlib import Path

import numpy as np


class MiniLM:
    def __init__(self, root=Path("models/memory")):
        import mlx.core as mx
        from tokenizers import Tokenizer

        self.mx = mx
        self.tokenizer = Tokenizer.from_file(str(root / "tokenizer.json"))
        self.tokenizer.no_padding()
        self.tokenizer.enable_truncation(max_length=256)
        self.weights = mx.load(str(root / "model.safetensors"))
        mx.eval(self.weights)

    def __call__(self, text):
        mx, w = self.mx, self.weights
        ids = mx.array(self.tokenizer.encode(text).ids)
        n = len(ids)

        def table(name, index):
            name = "embeddings." + name + "_embeddings."
            return mx.dequantize(*(w[name + k][index] for k in ("weight", "scales", "biases")),
                                 group_size=64, bits=4)

        def norm(x, path):
            return mx.fast.layer_norm(x, w[path + ".LayerNorm.weight"],
                                      w[path + ".LayerNorm.bias"], 1e-12)

        x = norm(table("word", ids) + table("position", mx.arange(n)) +
                 table("token_type", mx.array([0])), "embeddings")
        for i in range(6):
            prefix = f"encoder.layer.{i}."

            def linear(h, name):
                base = prefix + name + "."
                return mx.quantized_matmul(h, w[base+"weight"], w[base+"scales"],
                                           w[base+"biases"], group_size=64, bits=4) + w[base+"bias"]

            q, k, v = [linear(x, "attention.self." + key).reshape(n, 12, 32)
                       .transpose(1, 0, 2)[None] for key in ("query", "key", "value")]
            y = mx.fast.scaled_dot_product_attention(q, k, v, scale=32**-.5)
            y = y[0].transpose(1, 0, 2).reshape(n, 384)
            x = norm(x + linear(y, "attention.output.dense"), prefix+"attention.output")
            y = linear(x, "intermediate.dense")
            y = y * .5 * (1 + mx.erf(y * (2 ** -.5)))
            x = norm(x + linear(y, "output.dense"), prefix+"output")
        vector = np.array(x.astype(mx.float32).mean(0))
        length = np.linalg.norm(vector)
        if not np.isfinite(length) or not length:
            raise ValueError("Invalid embedding")
        return vector / length
