"""The logits binary (//logits:logits) against Hugging Face transformers and the float64 oracle.

  tests/logits_vs_hf.py [BINARY]      (default: bazel-bin/logits/logits)

For each of the 12 prompts in reference/expected.json it runs the binary on the prompt, decodes its
50257 hex lines to f32, and compares them with the logits at the prompt's last position from
  (a) HF transformers' GPT-2 in float32, and
  (b) the float64 oracle, reference/gpt2_ref.py, which transcribes the Spec.
It prints the largest absolute difference per prompt, and the largest relative one, which is the
absolute difference divided by the largest logit's size on that prompt (logits near 0 make an
entry-by-entry ratio meaningless). It asserts both against the tolerances below, and that the
binary's argmax is the oracle's on every prompt.

Run: .venv/bin/python tests/logits_vs_hf.py
"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import torch
from transformers import GPT2LMHeadModel

ROOT = Path(__file__).resolve().parent.parent
W = ROOT / "weights" / "gpt2"
sys.path.insert(0, str(ROOT / "reference"))
import gpt2_ref as G  # noqa: E402

# Measured on these 12 prompts (4 to 31 tokens; the largest logit's size is 50 to 170 on each):
# the binary differs from HF's float32 model by at most 3.5e-4, and from the float64 oracle by at
# most 3.4e-4; relative to the largest logit, by at most 3.1e-6. That is float32 rounding through
# twelve blocks, summed in another order than HF's. The tolerances leave about 3x headroom over the
# worst case seen, so another summation order or thread split still passes, while a real error (a
# wrong weight, a missed layer norm, an off-by-one position) moves logits by far more and fails.
ABS_TOLERANCE = 1e-3
REL_TOLERANCE = 1e-5


def run_binary(binary, prompt):
    args = [str(binary), str(W / "model.safetensors"), str(W / "vocab.json"), str(W / "merges.txt")]
    run = subprocess.run(args, input=prompt.encode(), capture_output=True, check=False)
    assert run.returncode == 0, f"exit {run.returncode}; stderr {run.stderr[-300:]!r}"
    lines = run.stdout.split(b"\n")
    assert lines[-1] == b"" and len(lines) == G.VOCAB + 1, f"{len(lines) - 1} lines, not {G.VOCAB}"
    for line in lines[:-1]:
        assert len(line) == 8 and line == line.lower(), line
    bits = np.array([int(line, 16) for line in lines[:-1]], dtype=np.uint32)
    return bits.view(np.float32)


def main():
    binary = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "bazel-bin" / "logits" / "logits").resolve()
    torch.set_num_threads(8)
    hf = GPT2LMHeadModel.from_pretrained(W, torch_dtype=torch.float32).eval()
    w = G.load()
    cases = json.loads((ROOT / "reference" / "expected.json").read_text())
    failures = 0
    worst = {"hf_abs": 0.0, "hf_rel": 0.0, "or_abs": 0.0, "or_rel": 0.0}
    print(f"{'prompt':>6} {'tokens':>6} | {'vs HF f32: abs':>14} {'rel':>9} | {'vs oracle f64: abs':>18} {'rel':>9} | argmax")
    for k, c in enumerate(cases):
        ids = c["prompt_ids"]
        ours = run_binary(binary, c["prompt"]).astype(np.float64)
        assert np.all(np.isfinite(ours))
        with torch.no_grad():
            theirs = hf(torch.tensor([ids])).logits[0, -1].numpy().astype(np.float64)
        oracle = G.logits(w, ids)[-1]
        hf_abs = float(np.max(np.abs(ours - theirs)))
        hf_rel = hf_abs / float(np.max(np.abs(theirs)))
        or_abs = float(np.max(np.abs(ours - oracle)))
        or_rel = or_abs / float(np.max(np.abs(oracle)))
        same = int(np.argmax(ours)) == int(np.argmax(oracle))
        for key, value in (("hf_abs", hf_abs), ("hf_rel", hf_rel), ("or_abs", or_abs), ("or_rel", or_rel)):
            worst[key] = max(worst[key], value)
        ok = same and max(hf_abs, or_abs) <= ABS_TOLERANCE and max(hf_rel, or_rel) <= REL_TOLERANCE
        failures += not ok
        print(f"{k:>6} {len(ids):>6} | {hf_abs:>14.3e} {hf_rel:>9.2e} | {or_abs:>18.3e} {or_rel:>9.2e} | "
              f"{int(np.argmax(ours))}{'' if same else ' != oracle ' + str(int(np.argmax(oracle)))}"
              f"{'' if ok else '  FAIL'}")
    print(f"largest: vs HF {worst['hf_abs']:.3e} abs, {worst['hf_rel']:.2e} rel; "
          f"vs oracle {worst['or_abs']:.3e} abs, {worst['or_rel']:.2e} rel "
          f"(tolerances {ABS_TOLERANCE:g} abs, {REL_TOLERANCE:g} rel); {failures} failures")
    assert failures == 0, f"{failures} prompts outside tolerance or with a different argmax"


if __name__ == "__main__":
    main()
