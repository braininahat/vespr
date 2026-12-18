"""Checks the tolerances of the Faithful evaluation (spec/src/Faithful.antt) against a real f32
run: GPT-2 in NumPy float32, whose matrix products go through BLAS in an order we don't know.
At each stage it compares the f32 result with the exact (float64) stage function of the stage's
own f32 inputs, and reports the largest error as a fraction of the Spec's tolerance. Every
fraction has to be below 1, and should be well below it, or the Spec would refuse honest code.
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gpt2_ref as G

UNIT = 2.0 ** -24
TINY = 2.0 ** -120
f32 = np.float32
worst = defaultdict(float)


def sum_tol(n, s):
    return 2 * (n + 2) * UNIT * s + (n + 2) * TINY


def note(stage, got, exact, tol):
    r = float(np.max(np.abs(got.astype(np.float64) - exact) / tol))
    worst[stage] = max(worst[stage], r)


def dense(stage, x, W, b):
    y = (x.astype(f32) @ W.astype(f32) + b.astype(f32)).astype(f32)
    x64 = x.astype(np.float64)
    exact = x64 @ W + b
    tol = sum_tol(W.shape[0], np.abs(x64) @ np.abs(W) + np.abs(b))
    note(stage, y, exact, tol)
    return y


def norm(stage, x, g, b):
    n = x.shape[-1]
    mu = (x.sum(-1, keepdims=True, dtype=f32) / f32(n)).astype(f32)
    d = (x - mu).astype(f32)
    var = ((d * d).sum(-1, keepdims=True, dtype=f32) / f32(n)).astype(f32)
    y = (g.astype(f32) * (d / np.sqrt(var + f32(G.LN_EPS))) + b.astype(f32)).astype(f32)
    x64 = x.astype(np.float64)
    d64 = x64 - x64.mean(-1, keepdims=True)
    s64 = np.sqrt((d64 * d64).mean(-1, keepdims=True) + G.LN_EPS)
    exact = g * d64 / s64 + b
    M = np.abs(x64).mean(-1, keepdims=True)
    tol = 4 * (n + 2) * UNIT * (np.abs(g) * (1 + np.abs(d64) / s64) * (1 + M / s64) + np.abs(b)) + (n + 2) * TINY
    note(stage, y, exact, tol)
    return y


def gelu(x):
    x = x.astype(f32)
    k = f32(np.sqrt(2 / np.pi))
    y = (f32(0.5) * x * (f32(1) + np.tanh(k * (x + f32(0.044715) * x * x * x)))).astype(f32)
    exact = G.gelu(x.astype(np.float64))
    note("gelu", y, exact, 32 * UNIT * np.abs(x.astype(np.float64)) + TINY)
    return y


def add(stage, a, b):
    y = (a.astype(f32) + b.astype(f32)).astype(f32)
    exact = a.astype(np.float64) + b.astype(np.float64)
    note(stage, y, exact, 2 * UNIT * (np.abs(a.astype(np.float64)) + np.abs(b.astype(np.float64))) + TINY)
    return y


def block(w, l, x):
    p = f"h.{l}."
    T, W = x.shape
    d = G.HEAD_WIDTH
    a = norm("ln_1", x, w[p + "ln_1.weight"], w[p + "ln_1.bias"])
    qkv = dense("c_attn", a, w[p + "attn.c_attn.weight"], w[p + "attn.c_attn.bias"])
    mixed = np.zeros((T, W), dtype=f32)
    for h in range(G.HEADS):
        q = qkv[:, h * d:(h + 1) * d]
        k = qkv[:, W + h * d:W + (h + 1) * d]
        v = qkv[:, 2 * W + h * d:2 * W + (h + 1) * d]
        for t in range(T):
            s = ((k[:t + 1] @ q[t]) * f32(0.125)).astype(f32)
            q64, k64 = q[t].astype(np.float64), k[:t + 1].astype(np.float64)
            note("score", s, (k64 @ q64) / 8, sum_tol(d, np.abs(k64) @ np.abs(q64)) / 8)
            e = np.exp((s - s.max()).astype(f32)).astype(f32)
            p_ = (e / e.sum(dtype=f32)).astype(f32)
            s64 = s.astype(np.float64)
            ex = np.exp(s64 - s64.max()); sm = ex / ex.sum()
            R = np.abs(s64).sum()
            note("softmax", p_, sm, UNIT * (2 * (t + 34) + 2 * R) * sm + TINY)
            o = (p_ @ v[:t + 1]).astype(f32)
            p64, v64 = p_.astype(np.float64), v[:t + 1].astype(np.float64)
            note("mix", o, p64 @ v64, sum_tol(t + 1, np.abs(p64) @ np.abs(v64)))
            mixed[t, h * d:(h + 1) * d] = o
    att = dense("c_proj", mixed, w[p + "attn.c_proj.weight"], w[p + "attn.c_proj.bias"])
    y = add("residual", x, att)
    a2 = norm("ln_2", y, w[p + "ln_2.weight"], w[p + "ln_2.bias"])
    pre = dense("c_fc", a2, w[p + "mlp.c_fc.weight"], w[p + "mlp.c_fc.bias"])
    out = dense("mlp_proj", gelu(pre), w[p + "mlp.c_proj.weight"], w[p + "mlp.c_proj.bias"])
    return add("residual", y, out)


def logits(w, tokens):
    T = len(tokens)
    x = add("embed", w["wte.weight"][tokens], w["wpe.weight"][:T])
    for l in range(G.LAYERS):
        x = block(w, l, x)
    f = norm("ln_f", x[-1:], w["ln_f.weight"], w["ln_f.bias"])[0]
    E = w["wte.weight"]
    lg = (E.astype(f32) @ f).astype(f32)
    f64 = f.astype(np.float64)
    note("logits", lg, E @ f64, sum_tol(len(f), np.abs(E) @ np.abs(f64)))
    return lg


if __name__ == "__main__":
    w = G.load()
    cases = json.loads((G.ROOT / "reference" / "expected.json").read_text())
    same = 0
    for c in cases[: int(sys.argv[1]) if len(sys.argv) > 1 else len(cases)]:
        toks = c["prompt_ids"]
        lg = logits(w, toks)
        same += int(np.argmax(lg) == c["generated_ids"][0])
    for k, v in sorted(worst.items()):
        print(f"{k:10} worst error / tolerance = {v:.4f}")
    print("first token agrees with the oracle:", same)
