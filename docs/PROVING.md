# Proving in Vespr: what works

Notes for whoever writes the next crate, learned the hard way on `kernels/`. Read `kernels/`
first: it is a small, complete example (one f32 dot product and a dense layer, proved against
the Spec's Stage tolerance with zero open goals).

## Build and iterate

```bash
cd <your worktree>   # a checkout that sits next to ../rattle, like the main one
PATH=$HOME/.local/bin:$PATH bazel build //<crate> 2>&1 | grep -v '^\[\|^INFO\|Loading\|Analyzing\|Computing\|sandbox\|panic hook' | grep -B1 -A12 '^error\|goal '
```

- One build takes 1 to 3 minutes. The first build of a fresh checkout also checks Rattle's core
  library (several minutes); `.bazelrc` shares a disk cache so later checkouts reuse it.
- Leave `?` as a proof to see its goal and the facts in scope, fully unfolded. The error shows
  the first ~150 bytes; long goals are cut, so make the hole's surroundings small.
- When a function has unanswered goals, the error lists every goal with the facts (`known.…`)
  available to it. That listing is the best documentation of field names.
- `antt check src` inside `spec/` checks the Spec alone in well under a second.

## Crate layout

- `src/lib.rt` with `#![targets("x86_64-linux")]` (so `usize` has 64 bits and overflow goals
  are easy), `specs/Lib.antt` (what values mean), `proofs/Lib.antt` (answers),
  `proofs/Invariants.antt` (loop invariants), more proof modules beside them.
- `BUILD.bazel`: `rattle_logic(name = "logic", libraries = {"//spec": "vespr"})` and
  `rattle_library(..., logic = ":logic", deps = [...])`. The Spec is imported as `vespr.<Module>`.
  For float lemmas depend on `@rattle//examples/ray_tracer/lemmas` (`Rattle.lemmas.specs.Floats`,
  `Rattle.lemmas.specs.Prelude`).
- A proof module other than `Lib`/`Invariants` is a plain AnTT file (no header needed) listed
  in `proofs/Lib.antt` as `pub mod Name`, and imported as `Rattle.<crate>.crate.proofs.Name`.
- `proofs/Lib.antt` starts with
  ```
  from RattleGenerated.Prelude use ThisTarget
  mod proofs ⦃this_target : ThisTarget⦄ where
  pub mod Dense
  pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic
  ```
  The default tactic proves the easy goals (bounds, overflow, lengths); answer only the rest.
- Goals are imported from `Rattle.<crate>.crate.needs` as `<fn>-<goal>-goal` and answered as
  `pub <fn>-<goal> {𝓁} : <fn>-<goal>-goal {𝓁}` / `<fn>-<goal> known = …`.
- Invariants: `from Rattle.<crate>.crate.given use <fn>-given` and
  `abbrev pub <fn> {𝓁} : <fn>-given {𝓁, _}`, `<fn> = record { loop-i = λ now. …; loop-i-measure = λ now. … }`.

## The facts a goal gets (`known`)

- `known.args.x.now` is a `&[f32]` argument as a `List Float`; for `&mut` there are `.old`/`.new`,
  and inside a loop the current value is `now.y.old` (the loop's `y = { old = …; new = … }`).
- `known.requires.<name>` for a named `requires <name> { … }`; an unnamed one is
  `known.requires.unnamed-1`, and its conjuncts are `.0`, `.1`, …
- `known.loop-i.invariant`, `known.loop-i.i`, `known.loop-i-test.is`, `known.len.ensures.value`
  (`len.result ≡ length …`), `known.element-x.is : get_elem? xs i ≡ Some v`,
  `known.i.is : i.result ≡ loop-i.i + 1`, `known.end-y : args.y.new ≡ loop-j.y`.
- A called function's contract: `known.<call>.ensures.<clause>`; `f32::mul_add` gives
  `ensures.number : NotNan (mul_add binary32 a b c) → result ≡ mul_add binary32 a b c`.

## AnTT habits that bite

- No type ascription `(e : T)`: write `let h : T = e in …`.
- `omega` sees only hypotheses bound by `let` or `λ`, not fields of `known`: bind them first
  (`let lt = known.loop-i-test.is in let h : i + 1 ≤ n = omega in …`).
- `from … use` lines go at the top of a file, never in a `where` block; a declaration sees only
  what is above it.
- `absurd omega` closes an impossible case. A tuple type `A × B × C` is one flat triple.
- Real-number goals: collect facts with `&` and call `linear facts (reify atom)` inside
  `unfolding follows` (see `kernels/proofs/Dense.antt`). Products of facts are `p ✕ q`; give the
  solver every product it needs, since it is linear over monomials. `≤±` goals are pairs.
- Equalities of reals: `≤_antisymm _ _ (linear …) (linear …)`.
- `unfoldable` Spec definitions (`sum`, `dense`, …) need `unfolding name` on the lemma.

## Floats

- `Rattle.lemmas.specs.Floats`: `mul_add_rounds`, `add_rounds`, `mul_rounds`, `div_rounds`,
  `sqrt_rounds`, then `rounding_error rounds size (fits, small)` gives finiteness and
  `real r - x ≤± bit 24 * (size + tiny / 8)` (`bit 24` is the Spec's `unit`).
- `IsFinite r` and NaN: see `finite_not_nan` in `kernels/proofs/Dense.antt`.
- Slices: `get_elem?-eq-get_or`, `get_or-set_same`, `get_or-set-ne` (native.List), and
  `at_bound` (Rattle.core.specs.Lemmas.Unsafe.Elements).
- Elementary functions: f32 `exp`, `tanh` have contracts `Near32 (exp x) result` (within about
  one ulp) in `library/core`; real-number facts are in `reals.Analysis.*` and
  `Rattle.core.specs.Lemmas.Numbers.Elementary.*` (e.g. `Hyperbolic`), and
  `reals.Theorems.mean_value_inequality`.

## Rules for every crate

- Never weaken a contract you were given, never add `proved = False`, axioms, `--unproved` or
  unproved code. If a contract you were given is false, stop and say why.
- Keep `spec/` unchanged unless you were asked to change it.
