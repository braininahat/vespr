# Vespr

**GPT-2, formally verified, end to end.** Vespr is a GPT-2 small inference binary written in [Rattle](https://github.com/anthropics/rattle), a Rust-like language whose proofs reach the machine code. Its contract says that the tokens it prints come from a faithful f32 evaluation of GPT-2 on your prompt, that it read only the three files you named and standard input, and that it wrote only to standard output and standard error. Then AI agents made it fast, unattended, and every speed-up they kept had to pass the same proofs.

![A planted softmax shortcut passes all three test suites but fails the proof; on a valid GPT-2 with sharper attention it prints only exclamation marks, while Vespr prints what HF transformers prints](bench/demo.svg)

What the proofs buy, in one example. The change above is the kind of speed-up an agent proposes: skip softmax's pass for the largest score, since GPT-2's scores are small. Every test passes, because on the real weights it prints the same text. The build fails, because Vespr's contract is about every weights file it accepts, and on one of them, the same GPT-2 with one layer's attention sharper, `exp` overflows and the shortcut prints `!!!!`. So a change like this never reaches the gate's speed test: the build fails first, without anyone having to find that file. Every step is real: [`bench/demo/run.sh`](bench/demo/run.sh) applies [the patch](bench/demo/softmax-shortcut.patch) in a throwaway worktree, runs the tests and the build, and records what each printed.

![Tokens per second, on a log scale, and lines of proof for each of the 23 accepted commits, with the rejected attempts marked between them](bench/timelapse.svg)

Each point is a commit that a Claude Code agent made with no human in the loop, which the gate accepted only after it re-proved the whole program ([How it got fast](#how-it-got-fast)). The chart is drawn by [`bench/render.py`](bench/render.py) from the gate's records alone; [`bench/timelapse.html`](bench/timelapse.html) is the same data with each commit's message on hover (download it and open it in a browser: GitHub shows HTML files as source).

## What is proved

`main` in [`app/src/main.rt`](app/src/main.rt) carries the whole claim:

```
fn main<level l>() -> u8
    always io { Own (Safe (specs.paths_in this-call.inputs.arguments)) io.log }
    ensures io {
        ExitsWith (specs.paths_in this-call.inputs.arguments) (specs.TooFew this-call.inputs.arguments)
          (specs.Answers this-call.inputs.arguments) (specs.Refuses this-call.inputs.arguments)
          result (all_calls io.log)
    }
```

In words, for `vespr WEIGHTS VOCAB MERGES N < prompt`:

- **Exit 0** only if it read the three files and the prompt whole, and printed the bytes of N tokens that are a faithful greedy continuation of the prompt ([`Run.Prints`](spec/src/Run.antt)).
- **Exit 3** only if the Spec allows a refusal ([`Run.Refuses`](spec/src/Run.antt)): a file not in GPT-2's form, N not in decimal, a prompt that is empty, not UTF-8 or leaves no room for N more tokens in the 1,024-token context, or generated tokens the vocabulary cannot spell.
- **Exit 2** only for too few arguments; **exit 1** only when a system call failed or a path was unusable.
- On every run, the only files it opens are the three it was named, and it reads standard input and writes only standard output and standard error ([`files/specs/Claims.antt`](files/specs/Claims.antt)).
- No undefined behavior, on any input and any interleaving of its threads.

The Spec in [`spec/src`](spec/src) is about 1,400 lines of AnTT, Rattle's proof language, meant to be read by a person:

| File | What it says |
|---|---|
| [`Gpt2.antt`](spec/src/Gpt2.antt) | GPT-2 over the real numbers: layer norm, causal attention, GELU, the logits |
| [`Faithful.antt`](spec/src/Faithful.antt) | What a floating-point run may compute: each stage within its own tolerance of the exact math, on its own inputs |
| [`Tokenizer.antt`](spec/src/Tokenizer.antt), [`Unicode.antt`](spec/src/Unicode.antt) | GPT-2's byte-level BPE, with its pre-split rule and Unicode classes |
| [`Json.antt`](spec/src/Json.antt), [`Files.antt`](spec/src/Files.antt), [`Safetensors.antt`](spec/src/Safetensors.antt) | How `vocab.json`, `merges.txt` and `model.safetensors` are read |
| [`Run.antt`](spec/src/Run.antt) | What the program prints for given files, prompt and count, and when it may refuse |

Why "faithful" and not "within ε of the real numbers": [ADR 0006](docs/adr/0006-faithful-evaluation-not-a-global-bound.md) shows that any error bound composed through GPT-2's twelve blocks is about 10⁵⁶, true and useless. The tolerances were checked against a real f32 run ([`reference/faithful_check.out`](reference/faithful_check.out)); honest code uses at most half of any of them.

A second program, `logits` ([`logits/src/main.rt`](logits/src/main.rt)), makes the same promises about files and exit statuses, and prints the logits after the prompt's last position: 50,257 lines, each an f32's bits in hex, whose values are the logits of a faithful evaluation ([`spec/src/Logits.antt`](spec/src/Logits.antt)). It exists so that the numbers, and not only the chosen tokens, can be compared with other implementations.

**Axioms: none.** Rattle lets a proof use an axiom (excluded middle, choice, or a foreign function's contract) only if the build rule lists it, and then writes the list to `vespr.verdict.axioms`. No rule in this repository lists one, and the gate below refuses any change to a build file. There are no foreign functions or unproved modules. The one `unsafe` block closes a file descriptor; in Rattle, `unsafe` marks code whose safety is proved in the logic rather than by the borrow checker, so it is proved like the rest.

## How it got fast

Every step below is a commit by a headless Claude Code agent, made with no human in the loop, and accepted by a gate ([`bench/gate.sh`](bench/gate.sh)) that a change passes only if:

- `bazel build` proves every goal, so both programs' `main` contracts still hold;
- `spec/`, the programs' own specs and everything in each `main.rt` above `main`'s body are byte-identical to the base;
- it touches only `*/src/*.rt`, `*/proofs/*.antt`, `*/specs/*.antt` and `compose/src/*.antt`: no build files, tests, reference data, benchmark or gate;
- no trust word appears more often than before (`axiom`, `unsafe`, `proved = False`, `foreign`, ...), and the verdict's axiom list is unchanged;
- the tests and the benchmark, taken from the base commit and not the candidate, pass: the same text as a float64 NumPy oracle on 12 prompts, logits within tolerance of HF transformers (once the `logits` program exists), and more tokens per second.

| Commit | Change (from the agent's commit message) | Tokens/s | Proof lines |
|---|---|---:|---:|
| `bf0a207` | The first proved binary: no cache, one thread | 0.071 | 17,515 |
| `00b78ef` | Keep the attention cache across generated tokens (a KV cache) | 4.0 | 17,552 |
| `6f15904` | Dense layers row by row, so the weights are read in order and the sums are independent | 24.6 | 17,662 |
| `c869a14` | The logits eight rows at a time | 46.0 | 17,880 |
| `70cf7ac` | The logits on seven threads, by fork and join | 54.0 | 17,977 |
| `a9e76f4` | The dense layers on seven threads | 81.0 | 18,215 |
| `21cfb0b` | Attention's scores and mix as independent sums | 87.2 | 18,698 |
| `35da7cf` | Dense columns eight rows at a time | 95.9 | 18,894 |
| `a13c425` | The MLP in six shares of rows, one fork per block | 103.6 | 20,089 |
| `ba2b274` | Attention by pairs of heads, one fork per block | 109.3 | 21,180 |
| `ca12c9d` | Two positions per pass: the second checks a guess copied from earlier text | 164.3 | 23,033 |
| `5a99874` | Both positions' attention in one fork, each weight read once for both | 171.9 | 24,648 |
| `96eb2a2` | Passes of up to four positions, drafting from the earlier text | 264.7 | 28,972 |
| `697638a` | Dense rows summed in eight f32 lanes (AVX2); passes of up to eight positions | 393.6 | 30,967 |
| `132e4b5` | Drafts that guess the separator after a new token; passes of up to 32 positions, the width doubling while drafts hold | 532.0 | 30,955 |
| `fe546ff` | The many-position MLP returns only its sums; each logits thread finds its own rows' best token | 637.4 | 31,421 |
| `d83b320` | Passes of up to 64 positions once a pass of 32 kept all its drafts | 705.5 | 31,849 |
| `36d0c07` | Drafts from the longest earlier match; passes of up to 128 positions; each weight read serves two positions | 788.6 | 32,611 |
| `0a32ad3` | One- and two-position passes rule out most of the vocabulary with exact int8 bounds, then compute the survivors in f32 | 858.9 | 35,287 |
| `09e3599` | Wide passes split across threads by position; the surviving logits in eight f32 lanes | 1,057.6 | 35,886 |
| `7f80460` | Wide passes write the attention cache from all seven threads; register tiles in the dense layers | 1,202.1 | 39,502 |
| `7fb39ad` | One-position passes reuse a pool of worker threads for the whole pass instead of starting threads per layer | 1,059.7 | 40,370 |
| `dafa5bf` | The same pool for two-position passes; GELU in eight f32 lanes; files read straight into one large zeroed buffer | 1,086.5 | 41,758 |

Twenty-three attempts were rejected: one changed `kernels/BUILD.bazel`; nineteen were not 2% faster than their base in the same run; three were slower on prompt 5. In three more rounds the agent ran out of time without committing. Every number in the table is the gate's own measurement at the time, on a machine with other work running, so numbers from different batches are not comparable: `7fb39ad` and `dafa5bf` measured below `7f80460` in absolute terms, yet each beat its own base in two alternating runs, and in a later side-by-side run `dafa5bf` was 15 to 30% faster than `7f80460` on prompts 4, 7 and 10 and about even on prompt 1; the benchmarks below are one later run of the final binary. The page [`bench/timelapse.html`](bench/timelapse.html) draws speed and proof effort per commit, rendered by [`bench/render.py`](bench/render.py) from the raw records in [`bench/history`](bench/history) and [`bench/rejections.jsonl`](bench/rejections.jsonl) alone.

The guess in `ca12c9d`, widened in `96eb2a2` and later, is prompt-lookup decoding: the token that followed the last earlier occurrence of the current token is computed alongside it, and kept only when greedy decoding agrees. The proof covers it, so the output is the greedy output, token for token. How much it helps depends on how repetitive the text is, which is why the benchmarks below report every prompt.

Since `5a99874` the gate times the base's binary and the candidate's alternately in the same run, so other load on the machine falls on both, and also checks that the candidate is not slower on prompts 5 and 10, where guessing helps least.

## Benchmarks

GPT-2 small, f32, CPU only, on an i9-14900KF with seven performance cores (CPUs 0, 2, 4, 6, 10, 12, 14), 128 tokens after prompt 1 of [`reference/prompts.json`](reference/prompts.json) (11 tokens). Measured by [`bench/baselines.sh`](bench/baselines.sh), which writes [`bench/baselines.json`](bench/baselines.json) with each command.

| System | 7 cores | 1 core |
|---|---:|---:|
| llama.cpp f32, greedy | 134 | 50 |
| PyTorch f32 (HF transformers, KV cache) | 108 | 56 |
| llama.cpp f32, prompt lookup drafting 1 | 238 | 91 |
| llama.cpp f32, prompt lookup drafting 3 | 383 | 130 |
| llama.cpp f32, prompt lookup drafting 8 | 586 | 179 |
| llama.cpp f32, prompt lookup drafting 16 | 683 | 193 |
| llama.cpp f32, prompt lookup drafting 32 | 800 | 214 |
| llama.cpp f32, prompt lookup drafting 64 | 827 | 224 |
| **Vespr** (`dafa5bf`, drafting up to 128) | **998** | **266** |

Vespr always runs seven threads; on one core they share it. Prompt lookup's gain depends on how much of the text repeats, so here is every prompt of [`reference/prompts.json`](reference/prompts.json) at seven cores (Vespr: mean of 3 runs; llama.cpp: median of 3):

| Prompt | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | geometric mean |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Vespr | **648** | **1149** | **833** | **542** | **607** | **205** | **666** | **705** | **279** | **577** | **276** | **662** | **537** |
| llama.cpp, lookup drafting 64 | 502 | 709 | 782 | 187 | 545 | 132 | 563 | 583 | 243 | 498 | 134 | 504 | 383 |

So: both print exactly the greedy text, and Vespr is now faster on all 12 prompts, by 6% (prompt 2) to 2.9× (prompt 3); geometric mean 537 against 383 tokens/s. On prompt 1 in the first table it runs 998 against 827 for llama.cpp's best setting, and 266 against 224 on one core. Without drafting, llama.cpp and PyTorch run 134 and 108 tokens/s on prompt 1. The machine was not idle (load average 3 to 4 from other work); that falls on all systems alike, but it is why the same prompt 1 measures differently in the two tables.

## Checking it yourself

```sh
git clone https://github.com/anthropics/rattle    # next to this repository; tested at 3237c14
(cd rattle/rattle && ./bootstrap.sh)              # builds the compiler; takes hours
git clone https://github.com/braininahat/vespr
cd vespr
bazel build //app:vespr //logits:logits //spec   # proves everything; the first run takes a long while
```

The weights are not in this repository. Download `model.safetensors`, `vocab.json`, `merges.txt` and `config.json` from [openai-community/gpt2](https://huggingface.co/openai-community/gpt2) into `weights/gpt2/`. Then:

```sh
echo -n "Once upon a time" | bazel-bin/app/vespr weights/gpt2/model.safetensors weights/gpt2/vocab.json weights/gpt2/merges.txt 40
```

Tests that tie the binary and the Spec to the rest of the world, run with a Python environment that has torch, transformers, numpy and safetensors:

| Test | What it checks |
|---|---|
| `tests/binary_vs_oracle.py BINARY` | 16 greedy tokens on each of 12 prompts, against the float64 oracle; the gate runs it on every commit |
| `tests/binary_vs_hf.py BINARY` | 128 greedy tokens on each of 12 prompts, byte for byte against HF transformers |
| `tests/logits_vs_hf.py BINARY` | The `logits` program on 12 prompts, against HF transformers (f32) and the oracle: at most 10⁻³ apart and 10⁻⁵ of the largest logit (measured on `dafa5bf`: 1.9 × 10⁻⁴ and 1.8 × 10⁻⁶), the same best token; the gate runs it on every commit |
| `tests/oracle_vs_hf.py` | The float64 oracle against HF transformers: largest logit difference 7.4 × 10⁻¹³ |
| `reference/spec_tokenizer.py` | The tokenizer Spec, transcribed, against HF's tokenizer on 20,013 texts |
| `reference/spec_files.py` | The JSON and file Specs, transcribed, against Python's `json` on 100,000 texts, and on the real files |
| `reference/faithful_check.py` | The Spec's tolerances against a real f32 run |
| `bench/test_gate.sh` | The gate, in a throwaway repository, against each way around it that we know of |

To run the agent loop: `python3 bench/agent_loop.py --iterations N` (it needs the `claude` CLI).

## What you still trust

- **The Spec.** The proofs show the binary meets it; only reading it shows it says what you want. It is short for that reason.
- **AnTT's kernel**, which checks every proof, and its native extension for natural numbers (`nat`), turned on in the Spec's project file: the kernel takes that extension's Rust arithmetic on trust to compute what the definitions say.
- **Rattle's front end**, from source to MIR, which is not proved: the verdict is a theorem about the MIR it produced. The step from MIR to machine code is proved, but the compiler binary that ran it was built without a verdict of its own. Rattle's [threat model](https://github.com/anthropics/rattle/blob/main/rattle/docs/THREAT_MODEL_DETAILS.md) has the details.
- **Linux** behaving as Rattle's model of its system calls says, and the **x86-64 processor** behaving as its model says.
- **Running out of memory or stack**, and panics, are not ruled out: a run may abort, though it cannot exit 0 with a wrong answer.

The tests above are evidence that these hold for the model files people actually use; they are not part of the proof.

## License

Apache 2.0, as Rattle.
