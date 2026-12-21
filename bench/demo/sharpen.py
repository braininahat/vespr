"""Writes a copy of GPT-2's weights whose attention in one layer is sharper.

    python3 bench/demo/sharpen.py SRC.safetensors DST.safetensors LAYER FACTOR

The layer's query and key projections (weights and biases) are multiplied by FACTOR, so its
attention scores grow by FACTOR². Every weight stays within the Spec's range for a weights file,
so Vespr accepts the file: it is a valid GPT-2, just not the one OpenAI trained."""
import sys
import numpy as np
from safetensors.numpy import load_file, save_file

src, dst, layer, c = sys.argv[1], sys.argv[2], int(sys.argv[3]), float(sys.argv[4])
t = load_file(src)
w, b = f"h.{layer}.attn.c_attn.weight", f"h.{layer}.attn.c_attn.bias"
W, B = t[w].copy(), t[b].copy()
W[:, :1536] *= c
B[:1536] *= c
t[w], t[b] = W, B
save_file(t, dst, metadata={"format": "pt"})
print(f"layer {layer} query and key x{c:g}; largest weight {float(np.abs(W).max()):.3f}")
