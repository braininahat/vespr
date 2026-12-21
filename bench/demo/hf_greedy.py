"""Greedy continuation by HF transformers, for comparison: hf_greedy.py MODEL_DIR TOKENIZER_DIR N < prompt"""
import sys
import torch
from transformers import GPT2LMHeadModel, GPT2TokenizerFast

model_dir, tok_dir, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
tok = GPT2TokenizerFast.from_pretrained(tok_dir)
m = GPT2LMHeadModel.from_pretrained(model_dir, torch_dtype=torch.float32).eval()
ids = tok(sys.stdin.read(), return_tensors="pt").input_ids
with torch.no_grad():
    g = m.generate(ids, max_new_tokens=n, do_sample=False, pad_token_id=50256)
sys.stdout.write(tok.decode(g[0, ids.shape[1]:]))
