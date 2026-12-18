# The Spec

What Vespr's first demo, a GPT-2 small inference binary, is proved to compute. It is written in AnTT over the real numbers, and it is the part a reader has to trust: check it against the GPT-2 paper and code, and every other line of Vespr is proved against it.

| File | States |
|---|---|
| `src/Real.antt` | Division by a known-positive number, and the positivity facts the Spec needs |
| `src/Linear.antt` | Vectors, matrices, dot products and GPT-2's dense layers |
| `src/Ops.antt` | Mean, variance, layer norm, tanh, GPT-2's GELU, softmax |
| `src/Gpt2.antt` | GPT-2's shape, its weights, causal self-attention, blocks, and the logits at each position |
| `src/Greedy.antt` | Greedy decoding as a relation, Certified tokens, and why a Certified token is a best next token |

## Checking it

Until Vespr is a Rattle crate, this folder is a plain AnTT project. It expects the Rattle checkout beside this repository, at `../../rattle`.

```sh
../../rattle/rattle/build/cargo/release/antt check --allow-holes src
```

## Open goals

- `certified-is-greedy` in `src/Greedy.antt`: arithmetic on absolute values. It belongs to `--certify` mode, which may launch with open goals (ADR 0005).

## Still to write

- **Tokenizer**: GPT-2's byte-level BPE, from the bytes of the prompt to token ids and back, as a function of its vocabulary and merge table. Its pre-tokenizer splits text with a regular expression over Unicode letter and number classes, so the Spec needs those classes.
- **Safetensors**: what a weights file means: an 8-byte little-endian header length, a JSON header naming each tensor's type, shape and byte range, then the raw bytes. With that, the meaning of each little-endian f32 as a real number, and the map from GPT-2's tensor names (`h.0.attn.c_attn.weight` and so on) to `Weights`.
- **Static bound**: the per-call Error bound of fast mode, which needs ranges for the inputs.
- **Effects**: the system calls the binary may make. This is stated in Rattle's contracts on `main`, not here.
