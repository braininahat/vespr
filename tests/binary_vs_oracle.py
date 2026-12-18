"""Checks a Vespr binary against the float64 oracle on every prompt in reference/expected.json.

  tests/binary_vs_oracle.py BINARY [THREADS]

For each of the 12 prompts, runs the binary for as many tokens as the oracle generated and checks
that it printed exactly the oracle's text. Exits 1 on the first difference, naming the prompt, and
prints the oracle's smallest margin between its top two logits on that prompt, since a float32
evaluation may only disagree with float64 where the top two are that close."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
W = ROOT / "weights" / "gpt2"


def main():
    binary = Path(sys.argv[1]).resolve()
    threads = sys.argv[2] if len(sys.argv) > 2 else "1"
    cases = json.loads((ROOT / "reference" / "expected.json").read_text())
    for k, case in enumerate(cases):
        n = len(case["generated_ids"])
        args = [str(binary), str(W / "model.safetensors"), str(W / "vocab.json"), str(W / "merges.txt"), str(n), threads]
        run = subprocess.run(args, input=case["prompt"].encode(), capture_output=True)
        want = case["generated_text"].encode()
        if run.returncode != 0 or run.stdout != want:
            print(f"prompt {k}: {case['prompt']!r}")
            print(f"  exit {run.returncode}; stderr {run.stderr[-300:]!r}")
            print(f"  got  {run.stdout!r}\n  want {want!r}")
            print(f"  oracle's smallest top-two margin: {min(s['margin'] for s in case['steps']):.4g}")
            sys.exit(1)
        print(f"prompt {k}: {n} tokens agree")
    print("all prompts agree with the oracle")


if __name__ == "__main__":
    main()
