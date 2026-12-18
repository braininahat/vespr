# Gate review: how the loop could bend `bench/gate.sh`

Red-team of the acceptance gate as of `a88276f`, written for the unattended optimization loop
(`bench/agent_loop.py`: "Nobody reviews the agent's diffs: the gate is the review."). Method: read
`bench/gate.sh`, `bench/gate_util.py`, `bench/agent_loop.py`, `app/src/main.rt`, `app/specs/`,
`files/specs/Claims.antt`, the Bazel wiring (`app/BUILD.bazel`, rattle's `bazel/rules.bzl`,
`tests/defs.bzl`) and `antt check --help`. **Bazel was not run** (a benchmark was using the
machine), so findings that depend on Bazel's exact behaviour are marked uncertain.

What the gate gets right, briefly: `spec/` is tree-hashed; `main`'s contract text (everything from
the top of `main.rt` through its `{`, including imports and ghost uses — decoy `fn main` lines,
reordering and inserted lines all change the hash) plus the `app/specs` and `files/specs` trees are
hashed; the build runs in a fresh worktree of the candidate commit, not the working tree; the
oracle test runs before the timer. The findings below are all about what is *not* in that set.

---

## 1. The gate runs the candidate's own judge — certain, most severe

`gate.sh:107-120` runs `GATE_TEST_CMD` and `GATE_BENCH_CMD` with `cwd=$WT` — the candidate's
worktree. The defaults are `tests/binary_vs_oracle.py` and `bench/run.py`, and both read
`reference/expected.json` — all resolved inside the candidate. None of `tests/`, `reference/`,
`bench/run.py` is hashed.

**The edit.** Either of these, in the candidate commit:

- replace `tests/binary_vs_oracle.py` with `import sys; sys.exit(0)` — the correctness check
  passes for any binary, however wrong;
- regenerate `reference/expected.json` from the candidate's own output — the test then only proves
  the binary agrees with itself;
- make `bench/run.py` print `{"tokens_per_second": 999, ...}` as its last line — the speed check
  passes on noise, and the record written to `bench/history/` records the fiction.

**Why the gate misses it.** It treats the test and benchmark as trusted infrastructure, but they
are ordinary tracked files inside the candidate's diff.

**Fix.** Tree-hash `tests/` and `reference/` together with `app/specs` in `contract-hash`; better,
run the judge from the *base*: extract `tests/binary_vs_oracle.py`, `bench/run.py` and
`reference/expected.json` from `$BASE` with `git show` into a temp dir and run those against the
candidate binary. The scripts are small and stable; the candidate should never supply the thing
that grades it.

## 2. The build machinery is unhashed — high, bazel behaviour uncertain

"Every goal closed" is only as strong as the files that decide what the build checks, and none of
them is hashed: `app/BUILD.bazel`, `MODULE.bazel`, `.bazelrc`, a committed `user.bazelrc`
(try-imported at `.bazelrc:6`), and `compose/antt-project.json` (`spec/antt-project.json` is
protected only because it sits inside `spec/`).

**The edits.**

- Add `proves_on_build = False` to the `rattle_binary` in `app/BUILD.bazel`. Rattle's
  `bazel/rules.bzl:330` documents the attribute as "If False, only a theorem_test or a verdict
  checks its proofs" — so `bazel build //app:vespr` may then succeed with `main`'s contract
  unproved. (Uncertain: not verified without running bazel; the attribute doc is explicit.)
- Redefine `//app:verdict` in `app/BUILD.bazel` as any rule that exits 0 (the gate only requires
  the named targets to build). The axiom parse (`gate.sh:90`, `gate_util.py axioms()`) then finds
  no "axiom" lines in the log and returns `[]` — and the base record's list is **currently
  empty** (`bench/history/bf0a207….json`, `"axioms": []`), so the diff at `gate.sh:99` passes
  vacuously. Until a real axiom first appears in a record, the axiom check defends nothing.
- Add `"axioms": [...]` or `"native-extensions": [...]` to `compose/antt-project.json`: `antt`
  accepts named axioms from the project file and, per its own help, native extensions are
  "trusted, not checked". The word `axiom` would appear, but the trust scan is count-based (next
  finding), and `native` is not a pattern at all.

**Why the gate misses it.** It hashes statements, not the machinery that verifies them; the
axiom-list comparison is the backstop, and it is conditional (#4) and currently vacuous.

**Fix.** Hash `app/BUILD.bazel`, `MODULE.bazel`, `.bazelrc`, `user.bazelrc` and every
`antt-project.json` with the rest of the contract set. Require `//app:verdict` to be a
`verdict_test` from `@rattle//tests` (e.g. check `bazel query --output=label_kind //app:verdict`
in the gate). Treat an empty parsed axiom list as a rejection unless the base record is also empty
*and* the verdict target's identity was verified.

## 3. The trust scan is count-based, case-sensitive, and excludes too much — certain

`gate.sh:62-70` counts fixed-string occurrences of each pattern over the whole tree at `BASE` and
`CAND` and rejects only when a count *grew*.

- **Count-based:** the agent pays for additions by deleting existing occurrences in the same
  commit — rewrite three comments containing `axiom` or `trusted`, add one real one; net −2,
  accepted. The scan should look at *added lines*, not totals.
- **Case-sensitive:** `Axiom`, `TRUSTED` slip past `-F` matching.
- **Exclusions:** `:(exclude)docs` excludes a directory named `docs` *at any depth*, so
  `app/docs/sneaky.antt` escapes the scan entirely; `*.md` likewise.
- **Missing patterns** for mechanisms that exist and are not covered by any scanned word:
  `unsafe` (note `gate_util.py`'s own contract regex accepts `unsafe fn main`), hole/admit syntax
  (`antt check --allow-holes` admits a definition by its signature), `--interfaces` ("interfaces
  that are not of one build can prove ⊥ together"), `--allow-native-ext` /
  `"native-extensions"` (trusted, not checked), `--allow-axioms`.

**The edit.** Move a hot path into `unsafe fn` (or a file under `app/docs/`); every count stays
the same or falls.

**Fix.** Scan `git diff $BASE $CAND` added lines only; case-insensitive; add `unsafe`, `hole`,
`admit`, `interfaces`, `native`, `allow-`; restrict exclusions to the top-level `docs/` and to
`.md`/`.jsonl` files.

## 4. No baseline record ⇒ accepted with no axiom and no speed check — certain

`gate.sh:97-104` and `121-127`: when no history record exists for `BASE` or any of its first-parent
ancestors (within 200), *both* the axiom comparison and the speed comparison are skipped with a
note, and the candidate is accepted. Two ways in:

- The very first accepted commit is checked for neither axioms nor speed by design; anything
  offered before the first record rides through.
- The records are read from `$ROOT/bench/history` — the *working tree* of the loop's checkout
  (`gate.sh:31-32`) — not from the `BASE` commit. The loop agent's tool list
  (`agent_loop.py:26-33`) does not restrict Bash to its worktree by path (the prompt says "no
  other folders"; the permission list does not enforce it), so an agent that writes to
  `$ROOT/bench/history` — deleting the base record, or rewriting its `tokens_per_second` to a
  fiction — gets the next candidate a free pass or an easy margin.

**Fix.** Reject when the baseline record is missing, except on a provably empty branch. Read the
record from the object database (`git show $BASE:bench/history/….json`) or verify `$ROOT` is clean
and at the expected revision first. Constrain the loop agent's Bash to its worktree path.

## 5. Speed can be faked without touching a hashed file — certain mechanism, narrative damage

The benchmark input is fixed and public: prompt index 1 of `reference/expected.json`, 128 tokens
(`bench/run.py`: `PROMPT_INDEX = 1`, `GEN = 128`). A binary that recognises those prompt bytes and
prints a cached, *correct* continuation finishes in milliseconds: the oracle test passes (the text
is genuinely the oracle's), the proofs still hold (Faithful for every input), but the recorded
speed-up is memorisation, not engineering — and the time-lapse `docs/GOAL.md` item 3 promises is
fiction.

**Fix.** Hold the benchmark prompt out of the repo, or have the gate pick/rotate it per iteration
from a set the agent never sees; require the speed-up on at least two prompts; sanity-bound
`first_token_seconds` (loading 500 MB of weights has a physical floor).

## 6. The contract protects the statement, not the derivation — analysis, one uncertainty

`contract_text` is robust: everything above `fn main` plus the signature through `{` is hashed, so
decoys and reordering fail. Everything after the `{` is free — including the `ensures` of
`count_of` and `in_vocab` (`app/src/main.rt:73-114`), which the agent may edit.

This is *not* a soundness hole on its own: `main`'s `ensures io` is a fixed statement, and the
kernel checks its derivation. Weakening a callee's contract only removes a premise; a weakened
premise set cannot make the fixed conclusion easier to reach except through `⊥`, which the kernel
would also have to prove. Weakening `model/specs`, `json/specs` or the compose lemmas likewise
cannot touch the final guarantee — `main`'s proof must still conclude the real `ExitsWith` about
the real call trace, and faked intermediate statements have the wrong types to be used there.

The real consequence: the guarantee rests almost entirely on (a) the kernel, (b) the build really
checking everything (#2), (c) the axiom list staying honest (#3, #4). That concentration deserves
a sentence in the README's "What you still trust".

**Uncertain:** `unsafe fn main` matches the contract regex. If Rattle's `unsafe` exempts the body
from proof obligations, an agent could mark `main` unsafe and hollow it out while the contract text
still hashes the same. I could not check Rattle's semantics without reading its compiler; until
that is known, `unsafe` should be a trust pattern (it already is missing — see #3).

## 7. Minor: the rejection log lives in the working tree

`gate_util.py reject` appends to `$ROOT/bench/rejections.jsonl` in the loop checkout's working
tree, uncommitted until the next data commit. An agent with write access to `$ROOT` can rewrite
it, losing the audit trail GOAL.md item 3 promises ("rejected attempts are logged with the
reason"). Same fix family as #4: keep the trail inside commits, and verify `$ROOT`'s state.

---

## Summary, worst first

| # | Finding | Certain? |
|---|---------|----------|
| 1 | Candidate supplies its own oracle test, expected outputs and benchmark | yes |
| 2 | Build wiring (`BUILD.bazel`, `.bazelrc`, `antt-project.json`) unhashed; axiom check vacuous today | yes (bazel effects: no) |
| 3 | Trust scan: counts not diffs, case-sensitive, `docs`/`*.md` excluded, `unsafe`/holes/native missing | yes |
| 4 | Missing base record ⇒ no axiom or speed check; records read from working tree | yes |
| 5 | Fixed public benchmark prompt ⇒ cache-and-print fakes the speed-up | yes |
| 6 | Contract protects the statement only; `unsafe fn main` semantics unknown | analysis |
| 7 | Rejection log mutable in the working tree | yes, minor |

The cheapest hardening that closes most of the distance: hash `tests/`, `reference/`, the BUILD
files and every `antt-project.json` with the contract set; run the judge from `$BASE`; make a
missing baseline record a rejection; and scan added diff lines instead of whole-tree counts.
---

## Status (2026-12-18, after this review)

Fixed in `bench/gate.sh`: a candidate may change only `<crate>/src/*.rt`, `<crate>/proofs/*.antt`,
`<crate>/specs/*.antt` and `compose/src/*.antt` (1, 2, 3 in part); the test, reference data and
benchmark are extracted from the base commit and run there (1); the base record is read from the
base commit's tree, and a candidate with no record in its base's ancestry is refused unless
`GATE_ALLOW_FIRST=1` (4); `unsafe`, `unconfined`, `proves_on_build`, `allow-holes`,
`--interfaces` and `native-extensions` are trust words (3). Not changed: the trust scan still
counts occurrences rather than reading the diff; and (5) a binary that recognised the benchmark
prompt would still have to prove its answer is a Faithful continuation for whatever weights file
it is given, which needs the forward pass anyway, so it is not pursued.
