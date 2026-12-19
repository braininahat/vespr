#!/usr/bin/env bash
# Self-contained test of bench/gate.sh in a throwaway git repo with a fake layout and fake commands.
set -euo pipefail

HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
GATE=$HERE/gate.sh
PY=${GATE_PYTHON:-/run/media/varun/hdd-data/repos/vespr/.venv/bin/python}
[ -x "$PY" ] || PY=python3
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
FAILS=0
pass() { echo "PASS  $1"; }
fail() { echo "FAIL  $1"; FAILS=$((FAILS + 1)); }

# ---- extractor unit tests ---------------------------------------------------------------------
ext() { "$PY" "$HERE/gate_util.py" contract-text; }
src=$'fn helper() -> u8 {\n    1\n}\n\nfn main() -> u8\n    requires a\n    always io { specs.X }\n{\n    body();\n}\n'
want=$'fn helper() -> u8 {\n    1\n}\n\nfn main() -> u8\n    requires a\n    always io { specs.X }\n'
[ "$(printf '%s' "$src" | ext; echo x)" = "$want"x ] && pass "extractor: everything up to main's body" || fail "extractor: everything up to main's body"
a=$(printf '%s' "$src" | ext); b=$(printf '%s' "${src/body()/other()}" | ext)
[ "$a" = "$b" ] && pass "extractor: body change invisible" || fail "extractor: body change invisible"
b=$(printf '%s' "${src/requires a/requires b}" | ext)
[ "$a" != "$b" ] && pass "extractor: clause change visible" || fail "extractor: clause change visible"
if printf 'fn main() -> u8 { 1 }\n' | ext >/dev/null 2>&1; then fail "extractor: malformed rejected"; else pass "extractor: malformed rejected"; fi
if printf 'fn other() {\n}\n' | ext >/dev/null 2>&1; then fail "extractor: missing main rejected"; else pass "extractor: missing main rejected"; fi

# ---- fake repo --------------------------------------------------------------------------------
# Candidates change only crate code (the gate refuses anything else); the fake build turns
# kernels/src/*.rt markers into a "binary" whose contents the fake judge reads, as the real
# judge reads the real binary. Records are committed, as the loop commits them.
R=$T/repo
mkdir -p "$R" "$T/fake"
cd "$R"
git init -q
git config user.email t@t; git config user.name t
mkdir -p spec/src app/src app/specs kernels/src kernels/proofs bench tests reference
printf "bench/rejections.jsonl\nbench/out/\nbazel-bin\n" >.gitignore
printf 'spec v1\n' >spec/src/S.antt
printf 'fn main() -> u8\n    always io { specs.X }\n{\n    work(1);\n}\n' >app/src/main.rt
printf 'pred lib\n' >app/specs/Lib.antt
mkdir -p logits/src logits/specs
printf 'fn main() -> u8\n    always io { specs.L }\n{\n    logits();\n}\n' >logits/src/main.rt
printf 'pred logits\n' >logits/specs/Lib.antt
printf 'proof a\nproof b\n' >kernels/proofs/K.antt
printf 'judge\n' >tests/t.py; printf '{}\n' >reference/expected.json; printf 'bench\n' >bench/run.py
echo 100 >kernels/src/speed.rt
cat >"$T/fake/build.sh" <<'B'
#!/usr/bin/env bash
[ ! -f kernels/src/fail_build.rt ] || { echo "error: open goal"; exit 1; }
mkdir -p bazel-bin/app
{ cat kernels/src/speed.rt; [ ! -f kernels/src/guard.rt ] || sed 's/^/guard /' kernels/src/guard.rt; [ ! -f kernels/src/fail_test.rt ] || echo FAIL; } >bazel-bin/app/vespr
echo "Verdict: 0 open goals"
echo "Axioms:"
if [ -f kernels/src/ax.rt ]; then sed 's/^/  - /' kernels/src/ax.rt; else echo "  (none)"; fi
# as Rattle does, the list goes to NAME.verdict.axioms when the rule lists axioms; a fake whose log
# says nothing (a cached build) must still be judged by that file
[ ! -f kernels/src/ax2.rt ] || cp kernels/src/ax2.rt bazel-bin/app/vespr.verdict.axioms
echo
echo "Done"
B
printf '#!/usr/bin/env bash\n[ -f tests/t.py ] && ! grep -q FAIL "$1"\n' >"$T/fake/test.sh"
cat >"$T/fake/bench.sh" <<'B'
#!/usr/bin/env bash
[ -f bench/run.py ] || exit 3
v=$(head -1 "$1")
# on a guard prompt, a binary may be slower than on the benchmark prompt ("guard N")
if [ -n "${BENCH_PROMPT:-}" ] && grep -q '^guard ' "$1"; then v=$(sed -n 's/^guard //p' "$1"); fi
echo "{\"threads\": 7, \"tokens\": 128, \"first_token_seconds\": 0.5, \"tokens_per_second\": $v}"
B
chmod +x "$T"/fake/*.sh
export GATE_BUILD_CMD="$T/fake/build.sh" GATE_TEST_CMD="$T/fake/test.sh <binary>" GATE_BENCH_CMD="$T/fake/bench.sh <binary>"
export GATE_WORKTREE_PARENT=$T/wt GATE_PYTHON=$PY GATE_LOGITS_TEST_CMD=
mkdir -p "$GATE_WORKTREE_PARENT"
git add -A; git commit -qm base
cur=$(git rev-parse HEAD)

# commit_with NAME 'shell mutation' -> creates a commit on top of $cur and sets $new
commit_with() {
  git checkout -q --detach "$cur"
  eval "$2"
  git add -A; git commit -qm "$1"
  new=$(git rev-parse HEAD)
}
# expect NAME accept|reject-STAGE : runs gate cur->new; on accept commits the record and advances cur
expect() {
  local name=$1 want=$2 rc=0 err
  err=$("$GATE" "$cur" "$new" 2>&1 >/dev/null) || rc=$?
  if [ "$want" = accept ]; then
    if [ $rc -eq 0 ] && [ -f "bench/history/$new.json" ]; then
      pass "$name"
      git add bench/history; git commit -qm "record $new"; cur=$(git rev-parse HEAD)
    else fail "$name (rc=$rc: $err)"; fi
  else
    local last stage
    last=$(tail -n 1 bench/rejections.jsonl 2>/dev/null || true)
    stage=$(printf '%s' "$last" | "$PY" -c 'import json,sys;print(json.loads(sys.stdin.read() or "{}").get("stage"))' 2>/dev/null || echo ?)
    if [ $rc -eq 1 ] && [ "$stage" = "${want#reject-}" ] && [ ! -f "bench/history/$new.json" ] && [ "$(printf '%s\n' "$err" | wc -l)" -eq 1 ]; then
      pass "$name  [$err]"
    else fail "$name (rc=$rc stage=$stage err=$err)"; fi
  fi
}

commit_with "first, no record" 'echo first >>kernels/proofs/K.antt'
expect "0 first candidate without a base record rejected" reject-record
export GATE_ALLOW_FIRST=1
expect "1 first candidate accepted with GATE_ALLOW_FIRST" accept
unset GATE_ALLOW_FIRST
first=$(git rev-parse HEAD~1)
grep -q 'no history record' "bench/history/$first.json" && pass "1b record notes missing base record" || fail "1b record notes missing base record"
"$PY" - "bench/history/$first.json" <<'P' && pass "1c record schema" || fail "1c record schema"
import json, sys
r = json.load(open(sys.argv[1]))
need = "commit parent subject time_utc tokens_per_second first_token_seconds threads tokens bench_raw build_seconds open_goals axioms proof_lines proof_files code_lines spec_hash contract_hash binary_sha256 gate_version".split()
assert all(k in r for k in need), [k for k in need if k not in r]
assert r["proof_lines"] == 3 and r["proof_files"] == 1 and r["axioms"] == [] and r["gate_version"] == 2 and len(r["binary_sha256"]) == 64, r
P

commit_with "faster" 'echo 110 >kernels/src/speed.rt'
expect "2 faster candidate accepted" accept
commit_with "equal" 'echo x >kernels/src/touch.rt'
expect "3a equal speed rejected" reject-speed
commit_with "slower" 'echo 90 >kernels/src/speed.rt'
expect "3b slower rejected" reject-speed
commit_with "within margin" 'echo 111 >kernels/src/speed.rt'
expect "3c gain below margin rejected" reject-speed
commit_with "spec" 'echo 200 >kernels/src/speed.rt; echo more >>spec/src/S.antt'
expect "4 spec change rejected" reject-spec
commit_with "contract" 'echo 200 >kernels/src/speed.rt; sed -i "s/always io/always net/" app/src/main.rt'
expect "5a main contract change rejected" reject-contract
commit_with "body only" 'echo 200 >kernels/src/speed.rt; sed -i "s/work(1)/work(2)/" app/src/main.rt'
expect "5b change inside main body accepted" accept
commit_with "logits contract" 'echo 300 >kernels/src/speed.rt; sed -i "s/specs.L/specs.M/" logits/src/main.rt'
expect "5c the logits program's contract change rejected" reject-contract
commit_with "logits specs" 'echo 300 >kernels/src/speed.rt; echo weaker >>logits/specs/Lib.antt'
expect "5d logits/specs change rejected" reject-contract
commit_with "app/specs" 'echo 300 >kernels/src/speed.rt; echo weaker >>app/specs/Lib.antt'
expect "6 app/specs change rejected" reject-contract
commit_with "axiom" 'echo 300 >kernels/src/speed.rt; echo "fn z() { axiom }" >app/src/z.rt'
expect "7a axiom word rejected" reject-trust
commit_with "unproved" 'echo 300 >kernels/src/speed.rt; echo "proved = False" >app/src/z.rt'
expect "7b proved = False rejected" reject-trust
commit_with "unsafe" 'echo 300 >kernels/src/speed.rt; echo "unsafe fn z() {}" >app/src/z.rt'
expect "7c unsafe rejected" reject-trust
commit_with "doc" 'echo 300 >kernels/src/speed.rt; echo "notes" >notes.md'
expect "7d any file outside code, proofs and crate specs rejected" reject-paths
commit_with "judge" 'echo 300 >kernels/src/speed.rt; echo "exit 0" >tests/t.py'
expect "7e changing the judge rejected" reject-paths
commit_with "wiring" 'echo 300 >kernels/src/speed.rt; echo "proves_on_build = False" >kernels/BUILD.bazel'
expect "7f changing build wiring rejected" reject-paths
commit_with "build" 'echo 400 >kernels/src/speed.rt; touch kernels/src/fail_build.rt'
expect "8 failing build rejected" reject-build
commit_with "test" 'echo 400 >kernels/src/speed.rt; touch kernels/src/fail_test.rt'
expect "9 failing test rejected" reject-test
commit_with "new axioms" 'echo 400 >kernels/src/speed.rt; echo Ax1 >kernels/src/ax.rt'
expect "10 changed axiom list rejected" reject-axioms
commit_with "axioms only in the verdict file" 'echo 400 >kernels/src/speed.rt; echo Ax2 >kernels/src/ax2.rt'
expect "10b axiom in the verdict's file, not the log, rejected" reject-axioms
commit_with "slower, records gone from disk" 'echo 150 >kernels/src/speed.rt'
rm -rf bench/history
expect "12 base record read from git, not the working tree" reject-speed
# The bar is the base's binary measured in the same run, not the number in its record: a record
# that understates the base (a noisy run) must not let a non-improvement through.
git checkout -q --detach "$cur"; git checkout -q -- bench/history
x=$(git rev-parse "$cur^")
sed -i 's/"tokens_per_second": [0-9.]*/"tokens_per_second": 1/' "bench/history/$x.json"
git commit -qam "a record that understates its binary"; cur=$(git rev-parse HEAD)
commit_with "beats the record, not the base" 'echo 201 >kernels/src/speed.rt'
expect "13 the base's binary sets the bar, not its record's number" reject-speed
# A kept base binary that no longer matches its record's hash is built again, not trusted.
echo 50 >"bench/out/bin/$x"
commit_with "slower than the base, faster than a swapped base binary" 'echo 150 >kernels/src/speed.rt'
expect "14 a swapped base binary is caught by its hash" reject-speed
[ "$(head -1 "bench/out/bin/$x")" = 200 ] && pass "14b the base binary was built again" || fail "14b the base binary was built again"
commit_with "faster on the benchmark prompt, slower elsewhere" 'echo 300 >kernels/src/speed.rt; echo 100 >kernels/src/guard.rt'
expect "15 slower on a guard prompt rejected" reject-speed
[ -z "$(git worktree list | grep vespr-gate-run || true)" ] && [ -z "$(ls "$GATE_WORKTREE_PARENT")" ] && pass "11 temp worktrees removed" || fail "11 temp worktrees removed"

echo
if [ "$FAILS" -eq 0 ]; then echo "all passed"; else echo "$FAILS FAILED"; exit 1; fi
