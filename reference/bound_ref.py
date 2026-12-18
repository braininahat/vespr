"""Prototype of the Static bound, on paper before it goes into AnTT: a forward error budget for
an f32 implementation of the Spec, evaluated on the exact (float64) run of each prompt.

Every vector carries an l-infinity error bound e (|computed - exact| <= e in each entry). Each
stage maps the exact inputs and their error bounds to an error bound for its output. The bounds
hold for any order of summation, with or without fused multiply-adds, so that optimizations
need not change the Spec. NU is the rounding of one f32 operation, with an eighth to spare.
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gpt2_ref as G

NU = 9 / 8 * 2.0 ** -24
EXP_REL = 2.0 ** -20       # relative error allowed of the implementation's exp
SQRT_REL = NU               # sqrt is correctly rounded


def gamma(n):
    return n * NU / (1 - n * NU)


def dense_err(x, ex, W, b):
    """y = x W + b, x̂ within ex of x (entrywise), W and b exact."""
    n = x.shape[-1]
    ax = np.abs(x) + ex
    prop = ex @ np.abs(W)                               # error carried in
    rnd = gamma(n + 1) * (ax @ np.abs(W) + np.abs(b))   # rounding, any order
    return prop + rnd


def layer_norm_err(x, ex, g, b):
    """Two-pass layer norm on one row x̂ within ex (scalar per row) of x. Returns None if the
    error could make the variance's root vanish."""
    n = x.shape[-1]
    mu = x.mean(-1, keepdims=True)
    d = x - mu
    var = (d * d).mean(-1, keepdims=True)
    sig = np.sqrt(var + G.LN_EPS)
    emu = ex + gamma(n + 1) * (np.abs(x).mean(-1, keepdims=True) + ex)
    ed = ex + emu + NU * (np.abs(d) + ex + emu)
    ad = np.abs(d) + ed
    evar = (2 * np.abs(d) * ed + ed * ed).mean(-1, keepdims=True) + gamma(n + 2) * ((ad * ad).mean(-1, keepdims=True) + G.LN_EPS)
    esig = evar / sig + SQRT_REL * (sig + evar / sig)
    if np.any(esig >= sig / 2):
        return None
    lo = sig - esig
    einv = esig / (sig * lo) + NU / lo          # |1/σ̂ - 1/σ|, with the division's rounding
    y_err = np.abs(g) * (ed / lo + np.abs(d) * einv) + NU * (np.abs(g) * ad / lo + np.abs(b)) * 3
    return y_err


def gelu_err(x, ex):
    """GELU with tanh: Lipschitz 1.13, plus the implementation's own error (relative, on its
    exp, and the dozen roundings around it), plus a tiny absolute term."""
    y = G.gelu(x)
    return 1.13 * ex + (EXP_REL * 4 + 16 * NU) * (np.abs(y) + np.abs(x)) + 1e-30


def block_err(w, l, x, ex):
    p = f"h.{l}."
    T, W = x.shape
    a = G.layer_norm(x, w[p + "ln_1.weight"], w[p + "ln_1.bias"])
    ea = layer_norm_err(x, ex, w[p + "ln_1.weight"], w[p + "ln_1.bias"])
    if ea is None:
        return None
    qkv = a @ w[p + "attn.c_attn.weight"] + w[p + "attn.c_attn.bias"]
    eqkv = dense_err(a, ea, w[p + "attn.c_attn.weight"], w[p + "attn.c_attn.bias"])
    q, k, v = qkv[:, :W], qkv[:, W:2 * W], qkv[:, 2 * W:]
    eq, ek, ev = eqkv[:, :W], eqkv[:, W:2 * W], eqkv[:, 2 * W:]
    out = np.zeros((T, W)); eout = np.zeros((T, W))
    d = G.HEAD_WIDTH
    scale = 1 / np.sqrt(d)
    for h in range(G.HEADS):
        s = slice(h * d, (h + 1) * d)
        S = q[:, s] @ k[:, s].T * scale
        eS = ((eq[:, s] @ (np.abs(k[:, s]) + ek[:, s]).T + np.abs(q[:, s]) @ ek[:, s].T)
              + gamma(d + 2) * ((np.abs(q[:, s]) + eq[:, s]) @ (np.abs(k[:, s]) + ek[:, s]).T)) * scale
        mask = np.tril(np.ones((T, T), dtype=bool))
        P = G.softmax(np.where(mask, S, -np.inf))
        # each score's error, and the max subtraction's rounding, move each weight by a factor
        es = np.where(mask, eS, 0).max(-1, keepdims=True) * 2 + NU * np.abs(np.where(mask, S, 0)).max(-1, keepdims=True) * 2
        fac = np.exp(2 * es) * (1 + EXP_REL) / (1 - EXP_REL) * (1 + gamma(T + 2)) - 1
        eP = P * fac
        V = v[:, s]; eV = ev[:, s]
        o = P @ V
        eo = eP @ (np.abs(V) + eV) + P @ eV + gamma(T + 1) * ((P + eP) @ (np.abs(V) + eV))
        out[:, s] = o; eout[:, s] = eo
    pw, pb = w[p + "attn.c_proj.weight"], w[p + "attn.c_proj.bias"]
    y = x + out @ pw + pb
    ey = ex + dense_err(out, eout, pw, pb) + NU * (np.abs(y) + ex)
    m = G.layer_norm(y, w[p + "ln_2.weight"], w[p + "ln_2.bias"])
    em = layer_norm_err(y, ey.max(-1, keepdims=True), w[p + "ln_2.weight"], w[p + "ln_2.bias"])
    if em is None:
        return None
    pre = m @ w[p + "mlp.c_fc.weight"] + w[p + "mlp.c_fc.bias"]
    epre = dense_err(m, em, w[p + "mlp.c_fc.weight"], w[p + "mlp.c_fc.bias"])
    hdn = G.gelu(pre); ehdn = gelu_err(pre, epre)
    z = y + hdn @ w[p + "mlp.c_proj.weight"] + w[p + "mlp.c_proj.bias"]
    ez = ey + dense_err(hdn, ehdn, w[p + "mlp.c_proj.weight"], w[p + "mlp.c_proj.bias"]) + NU * (np.abs(z) + ey)
    return z, ez.max(-1, keepdims=True)


def logits_bound(w, tokens):
    T = len(tokens)
    x = w["wte.weight"][tokens] + w["wpe.weight"][:T]
    ex = NU * np.abs(x).max(-1, keepdims=True)
    for l in range(G.LAYERS):
        r = block_err(w, l, x, ex)
        if r is None:
            return None, l
        x, ex = r
    f = G.layer_norm(x, w["ln_f.weight"], w["ln_f.bias"])
    ef = layer_norm_err(x, ex, w["ln_f.weight"], w["ln_f.bias"])
    if ef is None:
        return None, "ln_f"
    last = f[-1]; elast = ef[-1]
    E = w["wte.weight"]
    el = elast @ np.abs(E).T + gamma(G.WIDTH + 1) * ((np.abs(last) + elast) @ np.abs(E).T)
    return el.max(), None


if __name__ == "__main__":
    w = G.load()
    cases = json.loads((G.ROOT / "reference" / "expected.json").read_text())
    for c in cases:
        toks = c["prompt_ids"] + c["generated_ids"][:-1]
        b, where = logits_bound(w, toks)
        m = min(s["margin"] for s in c["steps"])
        print(f"{c['prompt'][:30]!r:34} T={len(toks):3}  bound={b if b is None else f'{b:.3e}'}  stopped_at={where}  min margin={m:.4f}", flush=True)
