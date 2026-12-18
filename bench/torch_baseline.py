"""PyTorch baseline: HF transformers GPT-2 small in f32 on the CPU, greedy, with a KV cache.
Prints generated tokens per second (after the prompt), the median of 5 runs."""
import json
import statistics
import sys
import time
from pathlib import Path

import torch
from transformers import GPT2LMHeadModel

ROOT = Path(__file__).resolve().parent.parent
threads = int(sys.argv[1])
torch.set_num_threads(threads)
GEN = int(sys.argv[2]) if len(sys.argv) > 2 else 128
case = json.loads((ROOT / "reference" / "expected.json").read_text())[1]
model = GPT2LMHeadModel.from_pretrained(ROOT / "weights" / "gpt2", torch_dtype=torch.float32).eval()
ids = torch.tensor([case["prompt_ids"]])
rates = []
with torch.inference_mode():
    for _ in range(6):
        out = model(ids, use_cache=True)
        past, tok = out.past_key_values, out.logits[0, -1].argmax().view(1, 1)
        start = time.perf_counter()
        for _ in range(GEN - 1):
            out = model(tok, past_key_values=past, use_cache=True)
            past, tok = out.past_key_values, out.logits[0, -1].argmax().view(1, 1)
        rates.append((GEN - 1) / (time.perf_counter() - start))
print(f"{statistics.median(rates[1:]):.2f}")
