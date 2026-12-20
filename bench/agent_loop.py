"""The unattended self-improvement loop: an agent makes the binary faster, the gate decides.

  bench/agent_loop.py [--iterations N] [--branch timelapse] [--model opus] [--hours H]

Each iteration starts a fresh worktree at the head of BRANCH, asks a headless Claude Code agent to
make one change that makes //app:vespr faster with every proof still closed, and runs
bench/gate.sh on what it committed. The gate accepts only if the build proves with no open goal,
spec/ and main's contract are unchanged, no trust was added, the oracle test passes, and it is
faster. An accepted change stays on BRANCH as the agent committed it, followed by a data commit
with its benchmark record; a rejected one is logged by the gate with its reason and dropped.
Nobody reviews the agent's diffs: the gate is the review.

The agent may run only the tools listed in TOOLS: no network, no push, no other folders."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "bench" / "out"

TOOLS = [
    "Read", "Edit", "Write", "Glob", "Grep",
    "Bash(bazel build:*)", "Bash(bazel query:*)", "Bash(git add:*)", "Bash(git commit:*)",
    "Bash(git diff:*)", "Bash(git status:*)", "Bash(git log:*)", "Bash(git show:*)",
    "Bash(git restore:*)", "Bash(ls:*)", "Bash(cat:*)", "Bash(head:*)", "Bash(tail:*)",
    "Bash(grep:*)", "Bash(wc:*)", "Bash(python3 tests/binary_vs_oracle.py:*)", "Bash(python3 tests/logits_vs_hf.py:*)",
    "Bash(python3 bench/run.py:*)", "Bash(antt check:*)", "Bash(objdump:*)",
]

PROMPT = """You are improving Vespr, GPT-2 small inference written in Rattle and proved correct against
a real-number Spec (README.md, docs/PROVING.md). Your goal: make the binary //app:vespr generate
tokens faster, while it still builds with every proof goal closed.

Make ONE focused change (or a few related ones) that you expect to speed it up, then commit it.
A gate will check your commit and reject it unless ALL of these hold:
- `bazel build //app:vespr //app:verdict //logits:logits //logits:verdict` succeeds: every
  function's proof goals are answered. //logits:logits is a second program (logits/src/main.rt)
  that prints the last position's logits through model::last_logits; it must keep proving, and
  its main's contract and logits/specs are held fixed like vespr's. If you change model's API,
  keep last_logits and logits working.
- spec/, app/specs/, files/specs/ and logits/specs/ are unchanged, and app/src/main.rt and
  logits/src/main.rt are unchanged from their first line to the line before main's body's `{`,
  character for character.
- Your commit changes only `<crate>/src/*.rt`, `<crate>/proofs/*.antt`, `<crate>/specs/*.antt`
  and `compose/src/*.antt`: no BUILD.bazel, MODULE.bazel, .bazelrc, tests/, reference/, bench/ or
  docs/ changes, and no new crates. The test and benchmark are taken from the base commit.
- No new `axiom`, `postulate`, `proved = False`, `--unproved`, `#[unproved]`, `trusted`,
  `foreign`, `unsafe`, `unconfined`, `proves_on_build`, `allow-holes`, `--interfaces` or
  `native-extensions` anywhere (outside docs and bench).
- `python3 tests/binary_vs_oracle.py bazel-bin/app/vespr` passes: the same text as the float64
  oracle on 12 prompts; and `python3 tests/logits_vs_hf.py bazel-bin/logits/logits` passes.
- Speed: the gate times the base's binary and yours alternately in one run (base, yours, base,
  yours) with `python3 bench/run.py <binary> 7` (benchmark prompt 1), and yours must be at least
  2% faster in both pairs. It also times prompts 5 and 10 (`python3 bench/run.py <binary> 7 5`),
  where guessing tokens from earlier text rarely helps: there yours may not be more than 2%
  slower. Tune nothing to the benchmark prompt's text.
You may change any other code, contract or proof, including the contracts of internal functions,
as long as the build proves.

Where things stand (this machine, 7 performance cores, 128 tokens): Vespr runs about 1000-1150
tokens/s on prompt 1 and 200-1150 across the 12 prompts (geometric mean about 540). Passes check up
to 128 drafted positions (from the longest earlier match); one- and two-position passes rule out
most of the vocabulary with int8 bounds and compute the survivors exactly, and reuse one pool of
worker threads per pass. llama.cpp f32 with 64-token prompt lookup on the same cores: about 830 on
prompt 1, geometric mean about 380; Vespr is ahead on every prompt, least on prompts 2 and 4.
The slowest prompts are 5, 8 and 10 (about 200-280 tokens/s), where few drafts hold and most
passes are one or two positions wide. Directions with the most payoff:
(1) make each pass cheaper, above all one- and two-position passes, which dominate prompts with
few repeats: the weights are 500 MB of f32, so a pass is bound by memory bandwidth: read each
weight once per pass for every position, keep all seven threads busy, avoid allocating per token.
The Spec's tolerances hold in any order of summation, so blocking and AVX2 are open: Rattle has
`Simd<f32, 8>` (see "SIMD" in /run/media/varun/hdd-data/repos/rattle/rattle/docs/GUIDE.md and
"Vectors" in docs/REFERENCE.md there; the lane contracts are in
library/core/specs/Numbers/Simd.antt). Many dot products still compile to scalar FMAs
(`objdump -d bazel-bin/app/vespr` counts about 640 scalar `vfmadd…ss` against about 200 8-lane
`vfmadd…ps %ymm`);
(2) better drafts where the earlier text matches less (prompts 5, 8 and 10 above all), without slowing the others; drafts must come from the prompt and generated text alone, never from anything tuned to these prompts. Read docs/PROVING.md before
writing proofs, and look at how the existing crates are proved (model/proofs/Two.antt proves the
two-position pass, model/proofs/Nway.antt the n-position one).

Build with `bazel build //app:vespr`. Proofs take minutes: iterate on pure lemmas with
`antt check src` in a scratch AnTT project when you can. When the build passes, run the oracle
test and the benchmark yourself, then commit with a message that says what you changed and what
it measured. If you cannot make the proof go through, do not commit a broken state: restore the
files and explain why in your final message.

{history}"""


def git(*args, cwd=ROOT):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def history_note():
    lines = []
    hist = sorted((ROOT / "bench" / "history").glob("*.json"), key=lambda p: json.loads(p.read_text()).get("time_utc", ""))
    for p in hist[-8:]:
        r = json.loads(p.read_text())
        lines.append(f"- accepted {r['commit'][:9]}: {r.get('subject', '')} ({r['tokens_per_second']} tok/s)")
    rej = ROOT / "bench" / "rejections.jsonl"
    if rej.exists():
        for line in rej.read_text().splitlines()[-8:]:
            r = json.loads(line)
            lines.append(f"- rejected {r['candidate'][:9]} at {r['stage']}: {r['reason']}")
    return ("What happened so far:\n" + "\n".join(lines)) if lines else "You are the first attempt."


def iteration(k, branch, model, timeout):
    base = git("rev-parse", branch)
    wt = ROOT.parent / f"vespr-loop-{k}-{base[:7]}"
    name = f"loop/{k}-{base[:7]}"
    git("worktree", "add", "-q", "-b", name, str(wt), base)
    # The model files are git-ignored: share them, so the agent can run the tests and the benchmark.
    (wt / "weights" / "gpt2").symlink_to(ROOT / "weights" / "gpt2")
    env = dict(os.environ, PATH=f"{ROOT}/.venv/bin:{Path.home()}/.local/bin:{ROOT.parent}/rattle/rattle/build/cargo/release:{os.environ['PATH']}",
               GIT_AUTHOR_NAME="Claude (agent loop)", GIT_AUTHOR_EMAIL="agent-loop@vespr.invalid",
               GIT_COMMITTER_NAME="Claude (agent loop)", GIT_COMMITTER_EMAIL="agent-loop@vespr.invalid")
    log = OUT / f"loop-{k}.json"
    try:
        start = time.time()
        run = subprocess.run(
            ["claude", "-p", PROMPT.replace("{history}", history_note()), "--model", model,
             "--output-format", "json", "--permission-mode", "acceptEdits",
             "--allowedTools", *TOOLS],
            cwd=wt, env=env, capture_output=True, text=True, timeout=timeout)
        log.write_text(run.stdout or run.stderr)
        cand = git("rev-parse", "HEAD", cwd=wt)
        if cand == base:
            print(f"[{k}] no commit after {time.time() - start:.0f}s", flush=True)
            with open(ROOT / "bench" / "rejections.jsonl", "a") as f:
                f.write(json.dumps({"candidate": base, "base": base, "stage": "agent",
                                    "reason": "the agent committed nothing", "time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                    "detail": (run.stdout or "")[-500:]}) + "\n")
            return
        gate = subprocess.run(["bash", "bench/gate.sh", base, cand], cwd=ROOT, env=env)
        if gate.returncode != 0:
            print(f"[{k}] {cand[:9]} rejected", flush=True)
            return
        # Accepted: the agent's commit, then a data commit with its record, become the branch.
        dest = wt / "bench" / "history"
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "bench" / "history" / f"{cand}.json", dest / f"{cand}.json")
        if (ROOT / "bench" / "rejections.jsonl").exists():
            shutil.copy(ROOT / "bench" / "rejections.jsonl", wt / "bench" / "rejections.jsonl")
        git("add", "bench/history", cwd=wt)
        if (wt / "bench" / "rejections.jsonl").exists():
            git("add", "bench/rejections.jsonl", cwd=wt)
        git("commit", "-q", "-m", f"bench: record {cand[:9]}", cwd=wt)
        git("branch", "-f", branch, git("rev-parse", "HEAD", cwd=wt))
        print(f"[{k}] {cand[:9]} accepted", flush=True)
    finally:
        # stop the round's Bazel server before its worktree goes, or idle servers pile up
        subprocess.run(["bazel", "shutdown"], cwd=wt, capture_output=True,
                       env={**os.environ, "PATH": f"{Path.home()}/.local/bin:{os.environ['PATH']}"})
        git("worktree", "remove", "--force", str(wt))
        subprocess.run(["git", "branch", "-D", name], cwd=ROOT, capture_output=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--iterations", type=int, default=10)
    ap.add_argument("--branch", default="timelapse")
    ap.add_argument("--model", default="opus")
    ap.add_argument("--hours", type=float, default=3.0, help="time limit for one agent")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    for k in range(a.iterations):
        iteration(k, a.branch, a.model, int(a.hours * 3600))


if __name__ == "__main__":
    sys.exit(main())
