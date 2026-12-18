# Vespr

**GPT-2, formally verified, end to end.** Vespr is a GPT-2 small inference binary written in [Rattle](https://github.com/anthropics/rattle), a Rust-like language whose proofs reach the machine code. Its contract says that the tokens it prints come from a faithful f32 evaluation of GPT-2 on your prompt, that it read only the three files you named and standard input, and that it wrote only to standard output and standard error. Then an AI agent made it fast, and every speed-up it kept had to pass the same proofs.

> Work in progress. This README states what the finished release will show; sections marked *pending* are not done yet.

## What is proved

The Spec in [`spec/src`](spec/src) is about 1,400 lines of AnTT, Rattle's proof language, meant to be read by a person:

| File | What it says |
|---|---|
| [`Gpt2.antt`](spec/src/Gpt2.antt) | GPT-2 over the real numbers: layer norm, causal attention, GELU, the logits |
| [`Faithful.antt`](spec/src/Faithful.antt) | What a floating-point run may compute: each stage within its own tolerance of the exact math, on its own inputs |
| [`Tokenizer.antt`](spec/src/Tokenizer.antt), [`Unicode.antt`](spec/src/Unicode.antt) | GPT-2's byte-level BPE, with its pre-split rule and Unicode classes |
| [`Json.antt`](spec/src/Json.antt), [`Files.antt`](spec/src/Files.antt), [`Safetensors.antt`](spec/src/Safetensors.antt) | How `vocab.json`, `merges.txt` and `model.safetensors` are read |
| [`Run.antt`](spec/src/Run.antt) | What the program prints for given files, prompt and count, and when it must refuse |

Why "faithful" and not "within ε of the real numbers": [ADR 0006](docs/adr/0006-faithful-evaluation-not-a-global-bound.md) shows that any error bound composed through GPT-2's twelve blocks is about 10⁵⁶, true and useless. The tolerances were checked against a real f32 run ([`reference/faithful_check.out`](reference/faithful_check.out)); honest code uses at most half of any of them.

*Pending:* the binary's verdict and its axiom list.

## How it got fast

*Pending:* the time-lapse, rendered from [`bench/history`](bench/history), with the gate that accepted each change.

## Benchmarks

GPT-2 small, f32, CPU only, on an i9-14900KF (seven performance cores online), 128 tokens after a 26-token prompt. *Pending:* Vespr's numbers, and the baselines measured again on an idle machine.

```sh
bench/baselines.sh   # llama.cpp (f32 GGUF) and PyTorch (HF transformers), 1 and 7 threads
```

## Checking it yourself

*Pending:* build and run instructions.

```sh
git clone https://github.com/anthropics/rattle    # next to this repository
(cd rattle/rattle && ./bootstrap.sh)              # builds the compiler; takes hours
git clone https://github.com/braininahat/vespr
cd vespr
bazel build //spec                                # checks the Spec
```

The weights are not in this repository. Download `model.safetensors`, `vocab.json`, `merges.txt` and `config.json` from [openai-community/gpt2](https://huggingface.co/openai-community/gpt2) into `weights/gpt2/`.

Tests that tie the Spec to the rest of the world, run with the Python environment in `.venv` (torch, transformers, numpy, safetensors):

| Test | What it checks |
|---|---|
| `reference/spec_tokenizer.py` | The tokenizer Spec, transcribed, against HF's tokenizer on 20,013 texts |
| `reference/spec_files.py` | The JSON and file Specs, transcribed, against Python's `json` on 100,000 texts, and on the real files |
| `tests/oracle_vs_hf.py` | The float64 oracle against HF transformers: largest logit difference 7.4 × 10⁻¹³ |
| `reference/faithful_check.py` | The Spec's tolerances against a real f32 run |

## What you still trust

*Pending:* the verdict's list. At least: AnTT's kernel, Rattle's front end and code generator (whose output the proofs speak about, but which is not itself proved), Linux's system calls behaving as Rattle's model says, and the x86-64 processor model.

## License

Apache 2.0, as Rattle.
