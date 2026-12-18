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
R=$T/repo
mkdir -p "$R" "$T/fake"
cd "$R"
git init -q
git config user.email t@t; git config user.name t
mkdir -p spec/src app/src app/specs kernels/proofs bench
printf "bench/history/\nbench/rejections.jsonl\nbench/out/\n" >.gitignore
printf 'spec v1\n' >spec/src/S.antt
printf 'fn main() -> u8\n    always io { specs.X }\n{\n    work(1);\n}\n' >app/src/main.rt
printf 'pred lib\n' >app/specs/Lib.antt
printf 'proof a\nproof b\n' >kernels/proofs/K.antt
echo 100 >speed.txt
cat >"$T/fake/build.sh" <<'B'
#!/usr/bin/env bash
[ ! -f fail_build ] || { echo "error: open goal"; exit 1; }
echo "Verdict: 0 open goals"
echo "Axioms:"
if [ -f ax.txt ]; then sed 's/^/  - /' ax.txt; else echo "  (none)"; fi
echo
echo "Done"
B
printf '#!/usr/bin/env bash\n[ ! -f fail_test ]\n' >"$T/fake/test.sh"
cat >"$T/fake/bench.sh" <<'B'
#!/usr/bin/env bash
echo "{\"threads\": 7, \"tokens\": 128, \"first_token_seconds\": 0.5, \"tokens_per_second\": $(cat speed.txt)}"
B
chmod +x "$T"/fake/*.sh
export GATE_BUILD_CMD="$T/fake/build.sh" GATE_TEST_CMD="$T/fake/test.sh" GATE_BENCH_CMD="$T/fake/bench.sh"
export GATE_WORKTREE_PARENT=$T/wt GATE_PYTHON=$PY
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
# expect NAME accept|reject-STAGE : runs gate cur->new; on accept advances cur
expect() {
  local name=$1 want=$2 rc=0 err
  err=$("$GATE" "$cur" "$new" 2>&1 >/dev/null) || rc=$?
  if [ "$want" = accept ]; then
    if [ $rc -eq 0 ] && [ -f "bench/history/$new.json" ]; then pass "$name"; cur=$new; else fail "$name (rc=$rc: $err)"; fi
  else
    local last stage
    last=$(tail -n 1 bench/rejections.jsonl 2>/dev/null || true)
    stage=$(printf '%s' "$last" | "$PY" -c 'import json,sys;print(json.loads(sys.stdin.read() or "{}").get("stage"))' 2>/dev/null || echo ?)
    if [ $rc -eq 1 ] && [ "$stage" = "${want#reject-}" ] && [ ! -f "bench/history/$new.json" ] && [ "$(printf '%s\n' "$err" | wc -l)" -eq 1 ]; then
      pass "$name  [$err]"
    else fail "$name (rc=$rc stage=$stage err=$err)"; fi
  fi
}

commit_with "first" 'echo 100 >speed.txt; echo first >>kernels/proofs/K.antt'
expect "1 first candidate accepted (no base record)" accept
grep -q 'no history record' "bench/history/$cur.json" && pass "1b record notes missing base record" || fail "1b record notes missing base record"
"$PY" - "bench/history/$cur.json" <<'P' && pass "1c record schema" || fail "1c record schema"
import json, sys
r = json.load(open(sys.argv[1]))
need = "commit parent subject time_utc tokens_per_second first_token_seconds threads tokens bench_raw build_seconds open_goals axioms proof_lines proof_files code_lines spec_hash contract_hash gate_version".split()
assert all(k in r for k in need), [k for k in need if k not in r]
assert r["proof_lines"] == 3 and r["proof_files"] == 1 and r["axioms"] == [] and r["gate_version"] == 1, r
P

commit_with "faster" 'echo 110 >speed.txt'
expect "2 faster candidate accepted" accept
commit_with "equal" 'echo 110 >speed.txt; echo x >touch.txt'
expect "3a equal speed rejected" reject-speed
commit_with "slower" 'echo 90 >speed.txt'
expect "3b slower rejected" reject-speed
commit_with "within margin" 'echo 111 >speed.txt'
expect "3c gain below margin rejected" reject-speed
commit_with "spec" 'echo 200 >speed.txt; echo more >>spec/src/S.antt'
expect "4 spec change rejected" reject-spec
commit_with "contract" 'echo 200 >speed.txt; sed -i "s/always io/always net/" app/src/main.rt'
expect "5a main contract change rejected" reject-contract
commit_with "body only" 'echo 200 >speed.txt; sed -i "s/work(1)/work(2)/" app/src/main.rt'
expect "5b change inside main body accepted" accept
commit_with "app/specs" 'echo 300 >speed.txt; echo weaker >>app/specs/Lib.antt'
expect "6 app/specs change rejected" reject-contract
commit_with "axiom" 'echo 300 >speed.txt; echo "fn z() { axiom }" >app/src/z.rt'
expect "7a axiom word rejected" reject-trust
commit_with "unproved" 'echo 300 >speed.txt; echo "proved = False" >app/src/z.rt'
expect "7b proved = False rejected" reject-trust
commit_with "doc mention" 'echo 300 >speed.txt; echo "an axiom, proved = False" >notes.md'
expect "7c mention in *.md is not counted" accept
commit_with "build" 'echo 400 >speed.txt; touch fail_build'
expect "8 failing build rejected" reject-build
commit_with "test" 'echo 400 >speed.txt; touch fail_test'
expect "9 failing test rejected" reject-test
commit_with "new axioms" 'echo 400 >speed.txt; echo Ax1 >ax.txt'
expect "10 changed axiom list rejected" reject-axioms
[ -z "$(git worktree list | grep vespr-gate-run || true)" ] && [ -z "$(ls "$GATE_WORKTREE_PARENT")" ] && pass "11 temp worktrees removed" || fail "11 temp worktrees removed"

echo
if [ "$FAILS" -eq 0 ]; then echo "all passed"; else echo "$FAILS FAILED"; exit 1; fi
