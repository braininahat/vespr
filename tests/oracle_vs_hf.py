"""The float64 oracle (reference/gpt2_ref.py) against Hugging Face transformers' GPT-2.

For each of the 12 prompts and each of the 16 greedy steps recorded in reference/expected.json,
it runs HF's model in float64 on the same tokens and checks that
  - HF's next token is the oracle's, and
  - every logit agrees with the oracle's to within TOLERANCE.
This ties the oracle, which transcribes the Spec, to the model everyone else runs. The binary is
then checked against the oracle's tokens by tests/binary_vs_oracle.sh.

Run: .venv/bin/python tests/oracle_vs_hf.py
"""
import json
import sys
from pathlib import Path

import numpy as np
import torch
from transformers import GPT2LMHeadModel

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "reference"))
import gpt2_ref as G

TOLERANCE = 1e-9  # both in float64: what is left is summation order


def main():
    torch.set_num_threads(8)
    hf = GPT2LMHeadModel.from_pretrained(ROOT / "weights" / "gpt2", torch_dtype=torch.float64).eval()
    w = G.load()
    cases = json.loads((ROOT / "reference" / "expected.json").read_text())
    worst = 0.0
    failures = 0
    for c in cases:
        toks = c["prompt_ids"] + c["generated_ids"]
        with torch.no_grad():
            hf_logits = hf(torch.tensor([toks])).logits[0].numpy()
        ours = G.logits(w, toks)
        n = len(c["prompt_ids"])
        for i in range(len(c["generated_ids"])):
            t = n - 1 + i
            diff = float(np.max(np.abs(hf_logits[t] - ours[t])))
            worst = max(worst, diff)
            if int(np.argmax(hf_logits[t])) != c["generated_ids"][i] or diff > TOLERANCE:
                failures += 1
                print(f"FAIL {c['prompt'][:30]!r} step {i}: HF token {int(np.argmax(hf_logits[t]))}, "
                      f"oracle {c['generated_ids'][i]}, largest logit difference {diff:.3e}")
    print(f"{len(cases)} prompts: largest logit difference {worst:.3e} (tolerance {TOLERANCE:g}), "
          f"{failures} failures")
    return failures


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
