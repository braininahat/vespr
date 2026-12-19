#!/usr/bin/env bash
# Acceptance gate: bench/gate.sh BASE CANDIDATE   (git revisions; run inside the repo)
# Accepts CANDIDATE only if spec/ and main's contract are unchanged, no trust was added, the
# build has zero open goals with the same axioms, the correctness test passes, and tokens/s beat
# BASE's by GATE_MARGIN. Accept: writes bench/history/<sha>.json, exit 0.
# Reject: appends to bench/rejections.jsonl, prints one reason on stderr, exit 1.
set -euo pipefail

# ---- paths and commands (override via environment) --------------------------------------------
MAIN_RT=app/src/main.rt                 # contract extracted from here (see gate_util.py)
SPECS_DIR=app/specs                     # hashed as a tree together with main's contract
BINARY_REL=bazel-bin/app/vespr          # built binary, relative to the worktree
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
UTIL=$HERE/gate_util.py
GATE_PYTHON=${GATE_PYTHON:-/run/media/varun/hdd-data/repos/vespr/.venv/bin/python}
[ -x "$GATE_PYTHON" ] || GATE_PYTHON=python3
GATE_MARGIN=${GATE_MARGIN:-0.02}
GATE_BUILD_CMD=${GATE_BUILD_CMD:-'PATH=$HOME/.local/bin:$PATH bazel build //app:vespr //app:verdict 2>&1'}
GATE_TEST_CMD=${GATE_TEST_CMD:-"\"$GATE_PYTHON\" tests/binary_vs_oracle.py <binary>"}
GATE_BENCH_CMD=${GATE_BENCH_CMD:-"\"$GATE_PYTHON\" bench/run.py <binary> 7"}
TRUST_PATTERNS=('proved = False' '--unproved' '#[unproved]' 'axiom' 'postulate' 'trusted' 'foreign'
  'unsafe' 'unconfined' 'proves_on_build' 'allow-holes' '--interfaces' 'native-extensions')
# A candidate may change only code, proofs and crate specs: never the build wiring, the tests, the
# reference data, the benchmark or this gate. (spec/, app/specs and files/specs are held fixed below.)
ALLOWED_PATHS='^([a-z_]+/(src/[^/]+\.rt|proofs/[^/]+\.antt|specs/[^/]+\.antt)|compose/src/[^/]+\.antt)$'
# -----------------------------------------------------------------------------------------------

[ $# -eq 2 ] || { echo "usage: $0 BASE CANDIDATE" >&2; exit 2; }
ROOT=$(git rev-parse --show-toplevel)
BASE=$(git -C "$ROOT" rev-parse --verify "$1^{commit}")
CAND=$(git -C "$ROOT" rev-parse --verify "$2^{commit}")
SHORT=$(git -C "$ROOT" rev-parse --short "$CAND")
PARENT_DIR=${GATE_WORKTREE_PARENT:-$(dirname "$ROOT")}
WT=$PARENT_DIR/vespr-gate-run-$SHORT
OUT=$ROOT/bench/out
HIST=$ROOT/bench/history
mkdir -p "$OUT" "$HIST"
LOG=$OUT/$CAND.build.log
NOTES=$(mktemp)
TMP=$(mktemp -d)

cleanup() {
  # a real build leaves a Bazel server per worktree: stop it, or they pile up across runs
  if [ -L "$WT/bazel-bin" ]; then (cd "$WT" && PATH=$HOME/.local/bin:$PATH bazel shutdown) >/dev/null 2>&1 || true; fi
  if [ -d "$WT" ]; then git -C "$ROOT" worktree remove --force "$WT" >/dev/null 2>&1 || rm -rf "$WT"; fi
  git -C "$ROOT" worktree prune >/dev/null 2>&1 || true
  rm -rf "$NOTES" "$TMP"
}
trap cleanup EXIT

reject() { # stage reason [detail]
  "$GATE_PYTHON" "$UTIL" reject "$ROOT" "$CAND" "$BASE" "$1" "$2" "${3:-}"
  echo "$2" >&2
  exit 1
}

# a. spec/ tree-identical
b_spec=$(git -C "$ROOT" rev-parse "$BASE:spec" 2>/dev/null || echo none)
c_spec=$(git -C "$ROOT" rev-parse "$CAND:spec" 2>/dev/null || echo none)
[ "$b_spec" = "$c_spec" ] || reject spec "spec/ changed" "base $b_spec candidate $c_spec"

# b. main's contract and app/specs unchanged
b_con=$("$GATE_PYTHON" "$UTIL" contract-hash "$ROOT" "$BASE")
c_con=$("$GATE_PYTHON" "$UTIL" contract-hash "$ROOT" "$CAND" --strict 2>"$TMP/err") ||
  reject contract "main's contract cannot be extracted" "$(cat "$TMP/err")"
[ "$b_con" = "$c_con" ] || reject contract "main's contract or app/specs changed" "base $b_con candidate $c_con"

# b2. only code, proofs and crate specs changed
bad_paths=$(git -C "$ROOT" diff --name-only "$BASE" "$CAND" | grep -Ev "$ALLOWED_PATHS" || true)
[ -z "$bad_paths" ] || reject paths "changed files outside code, proofs and crate specs" "$bad_paths"

# c. no trust added (tracked files outside docs/, bench/, *.md)
count_trust() { # rev pattern
  git -C "$ROOT" grep -I -o -F -e "$2" "$1" -- . ':(exclude)docs' ':(exclude)bench' ':(exclude)*.md' 2>/dev/null | wc -l || true
}
for p in "${TRUST_PATTERNS[@]}"; do
  nb=$(count_trust "$BASE" "$p")
  nc=$(count_trust "$CAND" "$p")
  [ "$nc" -le "$nb" ] || reject trust "trust added: '$p' count grew" "base $nb candidate $nc"
done

# d. build in a sibling worktree of the candidate
git -C "$ROOT" worktree prune
[ ! -e "$WT" ] || git -C "$ROOT" worktree remove --force "$WT" 2>/dev/null || rm -rf "$WT"
git -C "$ROOT" worktree add --detach "$WT" "$CAND" >/dev/null 2>&1 || reject build "cannot create worktree" "$WT"
# the model files are untracked (weights/ itself is the loader crate): share them with the worktree
if [ -d "$ROOT/weights/gpt2" ] && [ ! -e "$WT/weights/gpt2" ]; then mkdir -p "$WT/weights"; ln -s "$ROOT/weights/gpt2" "$WT/weights/gpt2"; fi
BIN=$WT/$BINARY_REL
export GATE_BINARY=$BIN
subst() { local c=$1; printf '%s' "${c//<binary>/$BIN}"; }

t0=$(date +%s.%N)
set +e
(cd "$WT" && bash -c "$(subst "$GATE_BUILD_CMD")") >"$LOG" 2>&1
build_rc=$?
set -e
build_seconds=$(echo "$(date +%s.%N) - $t0" | bc 2>/dev/null || "$GATE_PYTHON" -c "import sys;print(round(float(sys.argv[1])-float(sys.argv[2]),2))" "$(date +%s.%N)" "$t0")
[ "$build_rc" -eq 0 ] || reject build "build failed (exit $build_rc)" "$(tail -n 20 "$LOG")"

"$GATE_PYTHON" "$UTIL" axioms <"$LOG" >"$TMP/axioms"
# The base's record, or its nearest first-parent ancestor's: the loop puts each accepted record in a
# data commit on top of the candidate, and that data commit is the next base.
# Read from the base commit itself, so nothing outside git can change what the candidate must beat.
base_rec=$TMP/none.json
for rev in $(git -C "$ROOT" rev-list --first-parent --max-count=200 "$BASE"); do
  if git -C "$ROOT" show "$BASE:bench/history/$rev.json" >"$TMP/base_rec.json" 2>/dev/null; then
    base_rec=$TMP/base_rec.json; break
  fi
done
[ -f "$base_rec" ] || [ "${GATE_ALLOW_FIRST:-0}" = 1 ] ||
  reject record "no history record in the base's ancestry (set GATE_ALLOW_FIRST=1 only for the first)" "$BASE"
if [ -f "$base_rec" ]; then
  "$GATE_PYTHON" "$UTIL" jget "$base_rec" axioms >"$TMP/base_axioms"
  if ! diff -q "$TMP/base_axioms" "$TMP/axioms" >/dev/null; then
    reject axioms "axiom list changed" "$(diff "$TMP/base_axioms" "$TMP/axioms" | head -n 20)"
  fi
else
  echo "axiom list not compared: no history record for base $BASE" >>"$NOTES"
fi

# The judge (tests, reference data, benchmark) comes from the base commit, never from the candidate.
JUDGE=$TMP/judge
mkdir -p "$JUDGE/weights"
git -C "$ROOT" archive "$BASE" tests reference bench/run.py | tar -x -C "$JUDGE" ||
  reject test "cannot extract the judge from the base" "$BASE"
ln -s "$ROOT/weights/gpt2" "$JUDGE/weights/gpt2"

# e. correctness
set +e
(cd "$JUDGE" && bash -c "$(subst "$GATE_TEST_CMD")") >"$TMP/test.out" 2>&1
test_rc=$?
set -e
[ "$test_rc" -eq 0 ] || reject test "correctness test failed (exit $test_rc)" "$(tail -n 20 "$TMP/test.out")"

# f. speed
set +e
(cd "$JUDGE" && bash -c "$(subst "$GATE_BENCH_CMD")") >"$TMP/bench.out" 2>"$TMP/bench.err"
bench_rc=$?
set -e
[ "$bench_rc" -eq 0 ] || reject speed "benchmark failed (exit $bench_rc)" "$(tail -n 20 "$TMP/bench.err")"
cand_tps=$("$GATE_PYTHON" -c "import json,sys;print(json.loads([l for l in open(sys.argv[1]).read().splitlines() if l.strip()][-1])['tokens_per_second'])" "$TMP/bench.out" 2>/dev/null) ||
  reject speed "benchmark output is not JSON with tokens_per_second" "$(tail -n 5 "$TMP/bench.out")"
if [ -f "$base_rec" ]; then
  base_tps=$("$GATE_PYTHON" "$UTIL" jget "$base_rec" tokens_per_second)
  "$GATE_PYTHON" "$UTIL" faster "$cand_tps" "$base_tps" "$GATE_MARGIN" ||
    reject speed "not faster: $cand_tps tok/s vs base $base_tps (margin $GATE_MARGIN)" "$cand_tps vs $base_tps"
else
  echo "speed not compared: no history record for base $BASE (candidate is the first)" >>"$NOTES"
fi

# accept
"$GATE_PYTHON" "$UTIL" record "$ROOT" "$CAND" "$BASE" "$TMP/bench.out" "$build_seconds" "$TMP/axioms" "$NOTES" >"$TMP/rec.json"
mv "$TMP/rec.json" "$HIST/$CAND.json"
echo "accepted $SHORT: $cand_tps tokens/s" >&2
exit 0
