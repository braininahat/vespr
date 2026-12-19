"""The binary's 128-token greedy continuation against HF transformers' (f32, PyTorch), byte for byte.

  tests/binary_vs_hf.py BINARY [TOKENS]

binary_vs_oracle.py is the gate's test (16 tokens, against the float64 oracle). This one runs longer
continuations, where the binary's guessed second position is kept most often. Both sides are f32 but
sum in different orders, so on a near-tie between the two best tokens they may part ways honestly;
a mismatch is reported with the token where it happens, to be checked against the oracle."""
import json
import subprocess
import sys
from pathlib import Path

import torch
from transformers import GPT2LMHeadModel, GPT2TokenizerFast

ROOT = Path(__file__).resolve().parent.parent
W = ROOT / "weights" / "gpt2"


def byte_decoder():
    # GPT-2's byte-level alphabet, inverted: token characters back to the bytes they stand for
    bs = list(range(ord("!"), ord("~") + 1)) + list(range(ord("¡"), ord("¬") + 1)) + list(range(ord("®"), ord("ÿ") + 1))
    cs, n = bs[:], 0
    for b in range(256):
        if b not in bs:
            bs.append(b); cs.append(256 + n); n += 1
    return {chr(c): b for b, c in zip(bs, cs)}


def main():
    binary = Path(sys.argv[1]).resolve()
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 128
    tok = GPT2TokenizerFast.from_pretrained(W)
    model = GPT2LMHeadModel.from_pretrained(W, torch_dtype=torch.float32).eval()
    dec = byte_decoder()
    bad = 0
    for k, case in enumerate(json.loads((ROOT / "reference" / "expected.json").read_text())):
        ids = tok(case["prompt"])["input_ids"]
        with torch.no_grad():
            out = model.generate(torch.tensor([ids]), max_new_tokens=n, do_sample=False, pad_token_id=50256)[0].tolist()
        gen = out[len(ids):]
        want = [bytes(dec[ch] for ch in tok.convert_ids_to_tokens(t)) for t in gen]
        got = subprocess.run([str(binary), str(W / "model.safetensors"), str(W / "vocab.json"), str(W / "merges.txt"), str(n)],
                             input=case["prompt"].encode(), capture_output=True, check=True).stdout
        if got == b"".join(want):
            print(f"prompt {k}: {n} tokens agree")
            continue
        bad += 1
        pos = 0
        for i, t in enumerate(want):
            if got[pos:pos + len(t)] != t:
                print(f"prompt {k}: differs at token {i} ({t!r} from HF)")
                break
            pos += len(t)
        else:
            print(f"prompt {k}: differs after the last token")
    print("all prompts agree with HF transformers" if not bad else f"{bad} prompts differ")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
