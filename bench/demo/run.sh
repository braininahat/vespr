#!/usr/bin/env bash
# The demo at the top of the README, run for real: a plausible speed-up that every test passes and
# the proof rejects, and a weights file on which the proof turns out to be right.
#
#   bench/demo/run.sh PROVED_VESPR_BINARY
#
# Works in a throwaway git worktree beside this repository, which it removes at the end. There it
# applies softmax-shortcut.patch, tries the real build (which must fail), then builds the same code
# with its proofs switched off so that the tests can run it. Nothing from that worktree is
# committed. Writes bench/demo/transcript.json, which bench/demo.py draws as bench/demo.svg.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
PROVED=$(realpath "$1")
PY=${PY:-$ROOT/.venv/bin/python}
WT=$ROOT/../vespr-demo-$$
OUT=$(mktemp -d)
P_CORES=0,2,4,6,10,12,14
SIDE=${SIDE_CORES:-16-31}
export PATH=$HOME/.local/bin:$PATH
trap 'cd "$ROOT"; (cd "$WT" 2>/dev/null && bazel shutdown >/dev/null 2>&1) || true; git -C "$ROOT" worktree remove --force "$WT" 2>/dev/null || true; rm -rf "$OUT"' EXIT

git -C "$ROOT" worktree add -q --detach "$WT" HEAD
cp "$ROOT"/user.bazelrc "$WT"/ 2>/dev/null || true
cd "$WT"
git apply "$ROOT/bench/demo/softmax-shortcut.patch"

# 1. The real build: proofs on. It must fail.
if taskset -c "$SIDE" bazel build //app:vespr >"$OUT/proved.log" 2>&1; then
  echo "the shortcut proved: the demo's premise is wrong" >&2; exit 1
fi
grep -m1 -o 'Checking the theorem of //[a-z_]*:[a-z_]* failed' "$OUT/proved.log" >"$OUT/proved.txt"

# 2. The same code with its proofs off, only here, so that the tests can run it.
for f in app/BUILD.bazel logits/BUILD.bazel; do
  sed -i 's/^    o3 = True,/    o3 = True,\n    proved = False,/' "$f"
  "$PY" - "$f" <<'EOF'
import re, sys
p = sys.argv[1]; s = open(p).read()
open(p, "w").write(re.sub(r"\nverdict_test\(\n(?:.*\n)*?\)\n", "\n", s))
EOF
done
taskset -c "$SIDE" bazel build //app:vespr //logits:logits >"$OUT/unproved.log" 2>&1
cp bazel-bin/app/vespr "$OUT/shortcut"; cp bazel-bin/logits/logits "$OUT/shortcut_logits"
cd "$ROOT"
taskset -c "$SIDE" "$PY" tests/binary_vs_oracle.py "$OUT/shortcut" | tail -1 >"$OUT/t1.txt"
taskset -c "$SIDE" "$PY" tests/binary_vs_hf.py "$OUT/shortcut" | tail -1 >"$OUT/t2.txt"
taskset -c "$SIDE" "$PY" tests/logits_vs_hf.py "$OUT/shortcut_logits" | tail -1 | sed 's/^largest: //' >"$OUT/t3.txt"

# 3. A valid GPT-2 weights file with sharper attention in layer 0.
mkdir -p "$OUT/sharp"
cp weights/gpt2/{vocab.json,merges.txt,config.json} "$OUT/sharp/"
"$PY" bench/demo/sharpen.py weights/gpt2/model.safetensors "$OUT/sharp/model.safetensors" 0 3 >"$OUT/sharpen.txt"
PROMPT="Once upon a time"
N=24
run() { printf '%s' "$PROMPT" | taskset -c "$P_CORES" "$1" "$OUT/sharp/model.safetensors" "$OUT/sharp/vocab.json" "$OUT/sharp/merges.txt" "$N"; }
run "$PROVED" >"$OUT/proved_out.txt"
run "$OUT/shortcut" >"$OUT/shortcut_out.txt"
printf '%s' "$PROMPT" | taskset -c "$SIDE" "$PY" bench/demo/hf_greedy.py "$OUT/sharp" weights/gpt2 "$N" 2>/dev/null >"$OUT/hf_out.txt"
# and on the real weights, the shortcut prints what Vespr prints
printf '%s' "$PROMPT" | taskset -c "$P_CORES" "$OUT/shortcut" weights/gpt2/model.safetensors weights/gpt2/vocab.json weights/gpt2/merges.txt "$N" >"$OUT/shortcut_real.txt"
printf '%s' "$PROMPT" | taskset -c "$P_CORES" "$PROVED" weights/gpt2/model.safetensors weights/gpt2/vocab.json weights/gpt2/merges.txt "$N" >"$OUT/proved_real.txt"

"$PY" - "$OUT" "$ROOT/bench/demo/transcript.json" "$PROMPT" "$N" "$(git -C "$ROOT" rev-parse --short HEAD)" <<'EOF'
import json, sys
from pathlib import Path
out, dst, prompt, n, commit = Path(sys.argv[1]), sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5]
r = lambda f: (out / f).read_text().strip("\n")
json.dump({
    "commit": commit, "prompt": prompt, "tokens": n,
    "patch": "bench/demo/softmax-shortcut.patch",
    "proved_build": r("proved.txt"),
    "tests": [["tests/binary_vs_oracle.py", r("t1.txt")], ["tests/binary_vs_hf.py", r("t2.txt")],
              ["tests/logits_vs_hf.py", r("t3.txt")]],
    "sharpen": r("sharpen.txt"),
    "real_weights": {"vespr": r("proved_real.txt"), "shortcut": r("shortcut_real.txt")},
    "sharp_weights": {"hf": r("hf_out.txt"), "vespr": r("proved_out.txt"), "shortcut": r("shortcut_out.txt")},
}, open(dst, "w"), indent=1, ensure_ascii=False)
print("wrote", dst)
EOF
