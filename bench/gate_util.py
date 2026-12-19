"""Helpers for bench/gate.sh (stdlib only). Subcommands:

  contract-text              stdin: main.rt   -> stdout: main's signature + clauses (exit 3 if malformed)
  contract-hash REV [--strict]   hash of main.rt up to main's body + tree hashes of the specs its contract names
  axioms                     stdin: build log -> stdout: sorted axiom list, one per line
  record ...                 build the bench/history JSON for an accepted candidate
  reject ...                 append one line to bench/rejections.jsonl
  faster CAND BASE MARGIN    exit 0 iff CAND > BASE * (1 + MARGIN)
  jget FILE KEY              print a JSON value (lists as lines)
"""
import fnmatch
import hashlib
import json
import re
import subprocess
import sys
import time

MAIN_RT = "app/src/main.rt"
# Every spec folder that main's contract names, so that no definition it relies on can change.
SPECS_DIRS = ["app/specs", "files/specs", "logits/specs"]
# Every program's main: each contract is held fixed.
MAIN_RTS = ["app/src/main.rt", "logits/src/main.rt"]
FN_MAIN = re.compile(r"^\s*(pub\s+)?(unsafe\s+)?fn\s+main\b")


class Malformed(Exception):
    pass


def contract_text(src):
    """main.rt from its first line (its imports and ghost uses, which say what the contract's names
    mean) up to the line before main's body's opening `{` line."""
    lines = src.replace("\r\n", "\n").split("\n")
    for i, line in enumerate(lines):
        if FN_MAIN.match(line):
            out = [l.rstrip() for l in lines[:i]]
            for l in lines[i:]:
                if l.strip() == "{" and out:
                    return "\n".join(out) + "\n"
                out.append(l.rstrip())
            raise Malformed("no line holding only `{` after fn main")
    raise Malformed("no fn main")


def git(root, *args):
    r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True)
    return r.returncode, r.stdout


def contract_hash(root, rev, strict):
    parts = []
    for main_rt in MAIN_RTS:
        rc, src = git(root, "show", f"{rev}:{main_rt}")
        if rc != 0:
            parts.append("nomain")
            continue
        try:
            parts.append(hashlib.sha256(contract_text(src).encode()).hexdigest())
        except Malformed as e:
            if strict:
                raise Malformed(f"{main_rt}: {e}")
            parts.append("malformed:" + hashlib.sha256(src.encode()).hexdigest())
    part = "\n".join(parts)
    specs = []
    for d in SPECS_DIRS:
        rc, tree = git(root, "rev-parse", f"{rev}:{d}")
        specs.append(tree.strip() if rc == 0 else "nospecs")
    return hashlib.sha256((f"{part}\n" + "\n".join(specs) + "\n").encode()).hexdigest()


NONE_WORDS = {"none", "(none)", "-", "0", "empty", "[]", "no axioms", "<none>"}


def axioms(log):
    found = []
    lines = log.splitlines()
    i = 0
    while i < len(lines):
        if "axiom" in lines[i].lower():
            i += 1
            while i < len(lines) and lines[i].strip():
                item = re.sub(r"^[\s\-*•+>]+", "", lines[i]).strip()
                if "axiom" in item.lower() and re.search(r"[:=]\s*$|^=+|^#+", item):
                    break  # another heading
                if item and item.lower() not in NONE_WORDS:
                    found.append(item)
                i += 1
        else:
            i += 1
    return sorted(set(found))


def ls_files(root, rev):
    return git(root, "ls-tree", "-r", "--name-only", rev)[1].splitlines()


def count_lines(root, rev, paths):
    n = 0
    for p in paths:
        n += git(root, "show", f"{rev}:{p}")[1].count("\n")
    return n


def utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def cmd_record(a):
    root, cand, base, bench_file, build_seconds, axioms_file, notes_file = a[:7]
    binary_sha256 = a[7] if len(a) > 7 else None
    bench = json.loads([l for l in open(bench_file).read().splitlines() if l.strip()][-1])
    sha = git(root, "rev-parse", cand)[1].strip()
    rc, parent = git(root, "rev-parse", f"{sha}^")
    files = ls_files(root, sha)
    proofs = [f for f in files if fnmatch.fnmatch(f, "*/proofs/*.antt") or fnmatch.fnmatch(f, "compose/src/*.antt")]
    code = [f for f in files if fnmatch.fnmatch(f, "*/src/*.rt")]
    rec = {
        "commit": sha,
        "parent": parent.strip() if rc == 0 else None,
        "subject": git(root, "log", "-1", "--format=%s", sha)[1].strip(),
        "time_utc": utc(),
        "tokens_per_second": bench["tokens_per_second"],
        "first_token_seconds": bench.get("first_token_seconds"),
        "threads": bench.get("threads"),
        "tokens": bench.get("tokens"),
        "bench_raw": bench,
        "build_seconds": float(build_seconds),
        "open_goals": 0,
        "axioms": [l for l in open(axioms_file).read().splitlines() if l],
        "proof_lines": count_lines(root, sha, proofs),
        "proof_files": len(proofs),
        "code_lines": count_lines(root, sha, code),
        "spec_hash": git(root, "rev-parse", f"{sha}:spec")[1].strip(),
        "contract_hash": contract_hash(root, sha, False),
        "notes": [l for l in open(notes_file).read().splitlines() if l],
        "binary_sha256": binary_sha256,
        "gate_version": 2,
    }
    print(json.dumps(rec, indent=1))


def main():
    c, a = sys.argv[1], sys.argv[2:]
    if c == "contract-text":
        try:
            sys.stdout.write(contract_text(sys.stdin.read()))
        except Malformed as e:
            print(e, file=sys.stderr)
            sys.exit(3)
    elif c == "contract-hash":
        try:
            print(contract_hash(a[0], a[1], "--strict" in a))
        except Malformed as e:
            print(e, file=sys.stderr)
            sys.exit(3)
    elif c == "axioms":
        print("\n".join(axioms(sys.stdin.read())))
    elif c == "record":
        cmd_record(a)
    elif c == "reject":
        root, cand, base, stage, reason, detail = a
        row = {"candidate": git(root, "rev-parse", cand)[1].strip() or cand,
               "base": git(root, "rev-parse", base)[1].strip() or base,
               "reason": reason, "stage": stage, "time_utc": utc(), "detail": detail}
        import os
        os.makedirs(f"{root}/bench", exist_ok=True)
        with open(f"{root}/bench/rejections.jsonl", "a") as f:
            f.write(json.dumps(row) + "\n")
    elif c == "faster":
        cand, base, margin = map(float, a)
        sys.exit(0 if cand > base * (1 + margin) else 1)
    elif c == "jget":
        v = json.load(open(a[0]))[a[1]]
        print("\n".join(v) if isinstance(v, list) else v)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
