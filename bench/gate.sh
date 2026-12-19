#!/usr/bin/env bash
# Acceptance gate: bench/gate.sh BASE CANDIDATE   (git revisions; run inside the repo)
# Accepts CANDIDATE only if spec/ and main's contract are unchanged, no trust was added, the
# build has zero open goals with the same axioms, the correctness test passes, and tokens/s beat
# the base's binary, measured alternately in the same run, by GATE_MARGIN in both of two pairs. Accept: writes bench/history/<sha>.json, exit 0.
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
# (the logits program is built wherever it exists; a candidate can't remove it, since that changes
# a BUILD file and its main's contract)
GATE_BUILD_CMD=${GATE_BUILD_CMD:-'PATH=$HOME/.local/bin:$PATH bazel build //app:vespr //app:verdict $([ -f logits/BUILD.bazel ] && echo //logits:logits //logits:verdict) 2>&1'}
GATE_TEST_CMD=${GATE_TEST_CMD:-"\"$GATE_PYTHON\" tests/binary_vs_oracle.py <binary>"}
# The second program's test: its logits against HF transformers and the oracle, within the stated
# tolerances. Skipped when the base has no such test (before the program existed).
GATE_LOGITS_TEST_CMD=${GATE_LOGITS_TEST_CMD-"\"$GATE_PYTHON\" tests/logits_vs_hf.py <logits>"}
LOGITS_REL=bazel-bin/logits/logits
GATE_BENCH_CMD=${GATE_BENCH_CMD:-"\"$GATE_PYTHON\" bench/run.py <binary> 7"}
# Prompts on which the candidate may not be slower than the base (by more than GATE_MARGIN), so that
# speed is not bought on the benchmark prompt alone: 5 and 10 are where guessing the next token
# from earlier text helps least.
GATE_GUARD_PROMPTS=${GATE_GUARD_PROMPTS-"5 10"}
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
WT_BASE=$PARENT_DIR/vespr-gate-base-$SHORT
OUT=$ROOT/bench/out
BINS=$OUT/bin                           # binaries of accepted commits, checked against their records
HIST=$ROOT/bench/history
mkdir -p "$OUT" "$HIST"
LOG=$OUT/$CAND.build.log
NOTES=$(mktemp)
TMP=$(mktemp -d)

drop_worktree() {
  # a real build leaves a Bazel server per worktree: stop it, or they pile up across runs
  if [ -L "$1/bazel-bin" ]; then (cd "$1" && PATH=$HOME/.local/bin:$PATH bazel shutdown) >/dev/null 2>&1 || true; fi
  if [ -d "$1" ]; then git -C "$ROOT" worktree remove --force "$1" >/dev/null 2>&1 || rm -rf "$1"; fi
}
cleanup() {
  drop_worktree "$WT"
  drop_worktree "$WT_BASE"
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

# b. each program's main contract (app, logits) and their specs unchanged
b_con=$("$GATE_PYTHON" "$UTIL" contract-hash "$ROOT" "$BASE")
c_con=$("$GATE_PYTHON" "$UTIL" contract-hash "$ROOT" "$CAND" --strict 2>"$TMP/err") ||
  reject contract "main's contract cannot be extracted" "$(cat "$TMP/err")"
[ "$b_con" = "$c_con" ] || reject contract "a main's contract or its specs changed" "base $b_con candidate $c_con"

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

# The verdict's axioms: Rattle writes NAME.verdict.axioms only for a rule that lists axioms, and a
# proof can use none that its rule doesn't list, so no file means none. (Candidates can't change
# BUILD files, so a rule can't start listing one.) A cached build prints no verdict, so the log
# is only a fallback.
if [ -f "$WT/$BINARY_REL.verdict.axioms" ]; then sort "$WT/$BINARY_REL.verdict.axioms" | sed '/^$/d' >"$TMP/axioms"
else "$GATE_PYTHON" "$UTIL" axioms <"$LOG" >"$TMP/axioms"; fi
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
if [ -n "$GATE_LOGITS_TEST_CMD" ] && [ -f "$JUDGE/tests/logits_vs_hf.py" ]; then
  set +e
  (cd "$JUDGE" && bash -c "${GATE_LOGITS_TEST_CMD//<logits>/$WT/$LOGITS_REL}") >"$TMP/logits.out" 2>&1
  test_rc=$?
  set -e
  [ "$test_rc" -eq 0 ] || reject test "logits test failed (exit $test_rc)" "$(tail -n 20 "$TMP/logits.out")"
fi

# f. speed. The base's binary and the candidate's run alternately in this one gate run (base,
# candidate, base, candidate), so whatever else loads the machine falls on both, and the candidate
# must beat the base by GATE_MARGIN in both pairs. The base's binary is the one its record names:
# kept in bench/out/bin when its hash matches the record, otherwise built again from that commit.
tps() { "$GATE_PYTHON" -c "import json,sys;print(json.loads([l for l in open(sys.argv[1]).read().splitlines() if l.strip()][-1])['tokens_per_second'])" "$1" 2>/dev/null; }
bench_one() {  # binary, output file
  set +e
  (cd "$JUDGE" && bash -c "${GATE_BENCH_CMD//<binary>/$1}") >"$2" 2>>"$TMP/bench.err"
  local rc=$?
  set -e
  [ "$rc" -eq 0 ] || reject speed "benchmark failed (exit $rc)" "$(tail -n 20 "$TMP/bench.err")"
  tps "$2" >/dev/null || reject speed "benchmark output is not JSON with tokens_per_second" "$(tail -n 5 "$2")"
}
mkdir -p "$BINS"
if [ -f "$base_rec" ]; then
  base_commit=$("$GATE_PYTHON" "$UTIL" jget "$base_rec" commit)
  want_hash=$("$GATE_PYTHON" "$UTIL" jget "$base_rec" binary_sha256 2>/dev/null || true)
  BASE_BIN=$BINS/$base_commit
  if [ -z "$want_hash" ] || [ ! -f "$BASE_BIN" ] || [ "$(sha256sum <"$BASE_BIN" | cut -d' ' -f1)" != "$want_hash" ]; then
    [ ! -e "$WT_BASE" ] || drop_worktree "$WT_BASE"
    git -C "$ROOT" worktree add --detach "$WT_BASE" "$base_commit" >/dev/null 2>&1 || reject speed "cannot create the base's worktree" "$base_commit"
    if [ -d "$ROOT/weights/gpt2" ] && [ ! -e "$WT_BASE/weights/gpt2" ]; then mkdir -p "$WT_BASE/weights"; ln -s "$ROOT/weights/gpt2" "$WT_BASE/weights/gpt2"; fi
    set +e
    (cd "$WT_BASE" && GATE_BINARY=$WT_BASE/$BINARY_REL bash -c "$GATE_BUILD_CMD") >"$OUT/$CAND.base-build.log" 2>&1
    rc=$?
    set -e
    [ "$rc" -eq 0 ] || reject speed "the base's binary did not build again (exit $rc)" "$base_commit"
    cp -L "$WT_BASE/$BINARY_REL" "$BASE_BIN.tmp" && mv "$BASE_BIN.tmp" "$BASE_BIN"
    drop_worktree "$WT_BASE"
    if [ -n "$want_hash" ] && [ "$(sha256sum <"$BASE_BIN" | cut -d' ' -f1)" != "$want_hash" ]; then
      echo "the base's binary, built again, differs from the one its record names" >>"$NOTES"
    fi
  fi
  pairs=()
  for p in 1 2; do
    bench_one "$BASE_BIN" "$TMP/bench.base$p.out"
    bench_one "$BIN" "$TMP/bench.cand$p.out"
    b=$(tps "$TMP/bench.base$p.out"); c=$(tps "$TMP/bench.cand$p.out")
    pairs+=("$b,$c")
    "$GATE_PYTHON" "$UTIL" faster "$c" "$b" "$GATE_MARGIN" ||
      reject speed "not faster: $c tok/s vs the base's $b in the same run (pair $p, margin $GATE_MARGIN)" "pairs: ${pairs[*]}"
  done
  for k in $GATE_GUARD_PROMPTS; do
    export BENCH_PROMPT=$k BENCH_RUNS=3
    bench_one "$BASE_BIN" "$TMP/guard.base$k.out"
    bench_one "$BIN" "$TMP/guard.cand$k.out"
    unset BENCH_PROMPT BENCH_RUNS
    b=$(tps "$TMP/guard.base$k.out"); c=$(tps "$TMP/guard.cand$k.out")
    "$GATE_PYTHON" "$UTIL" faster "$c" "$b" "-$GATE_MARGIN" ||
      reject speed "slower on prompt $k: $c tok/s vs the base's $b in the same run" "guard prompt $k"
    echo "prompt $k: base $b, candidate $c tok/s" >>"$NOTES"
  done
  # the record keeps the candidate's mean and every pair
  "$GATE_PYTHON" - "$TMP/bench.cand2.out" "${pairs[@]}" >"$TMP/bench.out" <<'PY'
import json, sys
last = json.loads([l for l in open(sys.argv[1]).read().splitlines() if l.strip()][-1])
pairs = [tuple(map(float, p.split(","))) for p in sys.argv[2:]]
last["tokens_per_second"] = round(sum(c for _, c in pairs) / len(pairs), 3)
last["pairs_base_candidate"] = pairs
print(json.dumps(last))
PY
  cand_tps=$(tps "$TMP/bench.out")
else
  bench_one "$BIN" "$TMP/bench.out"
  cand_tps=$(tps "$TMP/bench.out")
  echo "speed not compared: no history record for base $BASE (candidate is the first)" >>"$NOTES"
fi

# accept
cp -L "$BIN" "$BINS/$CAND.tmp" && mv "$BINS/$CAND.tmp" "$BINS/$CAND"
"$GATE_PYTHON" "$UTIL" record "$ROOT" "$CAND" "$BASE" "$TMP/bench.out" "$build_seconds" "$TMP/axioms" "$NOTES" \
  "$(sha256sum <"$BINS/$CAND" | cut -d' ' -f1)" >"$TMP/rec.json"
mv "$TMP/rec.json" "$HIST/$CAND.json"
echo "accepted $SHORT: $cand_tps tokens/s" >&2
exit 0
