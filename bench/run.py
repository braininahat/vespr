"""Times one build of the binary: generation speed and prompt time, on the benchmark prompt.

  bench/run.py BINARY [THREADS [PROMPT]]   (or BENCH_PROMPT=k for prompt k; BENCH_RUNS=n runs)

Runs the binary on reference/prompts.json's benchmark prompt for 1 and for 128 tokens, 5 times
each, and prints JSON: tokens per second after the first token (127 / (t128 − t1), from the
medians), and the median time to the first token (loading the weights included). It checks no
output: the gate runs tests/binary_vs_oracle.py first, so a wrong binary is never timed."""
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
W = ROOT / "weights" / "gpt2"
P_CORES = "0,2,4,6,10,12,14"
PROMPT_INDEX = int(os.environ.get("BENCH_PROMPT", "1"))
GEN = 128
# Runs per measurement; the first, naive version takes about half an hour a run, so it is run once.
RUNS = int(os.environ.get("BENCH_RUNS", "5"))


def run(binary, n, threads):
    case = json.loads((ROOT / "reference" / "expected.json").read_text())[PROMPT_INDEX]
    cores = ",".join(P_CORES.split(",")[:threads])
    args = ["taskset", "-c", cores, str(binary), str(W / "model.safetensors"), str(W / "vocab.json"),
            str(W / "merges.txt"), str(n), str(threads)]
    start = time.perf_counter()
    out = subprocess.run(args, input=case["prompt"].encode(), capture_output=True, check=True).stdout
    return time.perf_counter() - start, out


def main():
    binary = Path(sys.argv[1]).resolve()
    threads = int(sys.argv[2]) if len(sys.argv) > 2 else 7
    if len(sys.argv) > 3:
        global PROMPT_INDEX
        PROMPT_INDEX = int(sys.argv[3])
    t1 = statistics.median(run(binary, 1, threads)[0] for _ in range(RUNS))
    runs = [run(binary, GEN, threads) for _ in range(RUNS)]
    t128 = statistics.median(t for t, _ in runs)
    print(json.dumps({
        "threads": threads,
        "runs": RUNS,
        "tokens": GEN,
        "first_token_seconds": round(t1, 4),
        "tokens_per_second": round((GEN - 1) / (t128 - t1), 3),
        "output_bytes": len(runs[0][1]),
    }))


if __name__ == "__main__":
    main()
