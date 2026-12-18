"""A float64 NumPy transcription of spec/src/Gpt2.antt, used as the test oracle.

It follows the Spec line by line (including its naive recomputation of attention),
so a mismatch between it and the Spec is easy to spot by reading the two side by side.
"""
import json
import sys
from pathlib import Path

import numpy as np
from safetensors.numpy import load_file

ROOT = Path(__file__).resolve().parent.parent
WEIGHTS = ROOT / "weights" / "gpt2"

LAYERS, HEADS, HEAD_WIDTH, VOCAB, CONTEXT = 12, 12, 64, 50257, 1024
WIDTH = HEADS * HEAD_WIDTH
LN_EPS = 1e-5


def load(path=WEIGHTS / "model.safetensors"):
    raw = load_file(str(path))
    w = {k: v.astype(np.float64) for k, v in raw.items()}
    return w


def layer_norm(x, g, b):
    mean = x.mean(axis=-1, keepdims=True)
    var = ((x - mean) ** 2).mean(axis=-1, keepdims=True)
    return g * (x - mean) / np.sqrt(var + LN_EPS) + b


def gelu(x):
    return 0.5 * x * (1.0 + np.tanh(np.sqrt(2.0 / np.pi) * (x + 0.044715 * x * x * x)))


def softmax(x):
    e = np.exp(x - x.max(axis=-1, keepdims=True))  # equal to exp(x)/Σexp over ℝ
    return e / e.sum(axis=-1, keepdims=True)


def block(w, l, x):
    p = f"h.{l}."
    T = x.shape[0]
    a = layer_norm(x, w[p + "ln_1.weight"], w[p + "ln_1.bias"])
    qkv = a @ w[p + "attn.c_attn.weight"] + w[p + "attn.c_attn.bias"]
    q, k, v = qkv[:, :WIDTH], qkv[:, WIDTH:2 * WIDTH], qkv[:, 2 * WIDTH:]
    out = np.zeros((T, WIDTH))
    for h in range(HEADS):
        s = slice(h * HEAD_WIDTH, (h + 1) * HEAD_WIDTH)
        scores = (q[:, s] @ k[:, s].T) / np.sqrt(HEAD_WIDTH)
        mask = np.tril(np.ones((T, T), dtype=bool))
        scores = np.where(mask, scores, -np.inf)
        out[:, s] = softmax(scores) @ v[:, s]
    y = x + out @ w[p + "attn.c_proj.weight"] + w[p + "attn.c_proj.bias"]
    m = layer_norm(y, w[p + "ln_2.weight"], w[p + "ln_2.bias"])
    hdn = gelu(m @ w[p + "mlp.c_fc.weight"] + w[p + "mlp.c_fc.bias"])
    return y + hdn @ w[p + "mlp.c_proj.weight"] + w[p + "mlp.c_proj.bias"]


def logits(w, tokens):
    T = len(tokens)
    assert 0 < T <= CONTEXT
    x = w["wte.weight"][tokens] + w["wpe.weight"][:T]
    for l in range(LAYERS):
        x = block(w, l, x)
    x = layer_norm(x, w["ln_f.weight"], w["ln_f.bias"])
    return x @ w["wte.weight"].T  # T × VOCAB


def greedy(w, prompt, n):
    toks = list(prompt)
    out = []
    for _ in range(n):
        lg = logits(w, toks)[-1]
        nxt = int(np.argmax(lg))
        order = np.argsort(lg)[::-1]
        out.append({"token": nxt, "margin": float(lg[order[0]] - lg[order[1]]),
                    "top": [[int(i), float(lg[i])] for i in order[:5]]})
        toks.append(nxt)
    return out


if __name__ == "__main__":
    from transformers import GPT2TokenizerFast
    tok = GPT2TokenizerFast.from_pretrained(str(WEIGHTS))
    w = load()
    prompts = json.loads((ROOT / "reference" / "prompts.json").read_text())
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 16
    cases = []
    for text in prompts:
        ids = tok.encode(text)
        steps = greedy(w, ids, n)
        gen = [s["token"] for s in steps]
        cases.append({"prompt": text, "prompt_ids": ids, "generated_ids": gen,
                      "generated_text": tok.decode(gen), "steps": steps})
        print(repr(text), "→", repr(tok.decode(gen)), "min margin %.4f" % min(s["margin"] for s in steps), flush=True)
    (ROOT / "reference" / "expected.json").write_text(json.dumps(cases, indent=1))
