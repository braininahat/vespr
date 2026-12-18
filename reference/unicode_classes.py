"""Measure, code point by code point, which class GPT-2's pre-tokenizer puts each character in.

GPT-2's pre-split regex is
    's|'t|'re|'ve|'m|'ll|'d| ?\\p{L}+| ?\\p{N}+| ?[^\\s\\p{L}\\p{N}]+|\\s+(?!\\S)|\\s+
so the only facts about a character that matter are: is it a letter (L), a number (N),
whitespace (S), or none of these (O). We ask Hugging Face's tokenizer, the reference the
binary is tested against, instead of trusting a Unicode database whose version may differ.
"""
import json
import sys
from pathlib import Path

import tokenizers
from tokenizers.pre_tokenizers import ByteLevel

pre = ByteLevel(add_prefix_space=False, use_regex=True)


def pieces(s):
    return len(pre.pre_tokenize_str(s))


def classify(c):
    ch = chr(c)
    if pieces("a" + ch) == 1:
        return "L"
    if pieces("1" + ch) == 1:
        return "N"
    if pieces("!" + ch) == 1:
        return "O"
    return "S"


def ranges(points):
    out = []
    for p in points:
        if out and out[-1][1] + 1 == p:
            out[-1][1] = p
        else:
            out.append([p, p])
    return out


if __name__ == "__main__":
    classes = {"L": [], "N": [], "S": [], "O": []}
    for c in range(0x110000):
        if 0xD800 <= c <= 0xDFFF:
            continue
        classes[classify(c)].append(c)
    result = {"tokenizers": tokenizers.__version__,
              "letter": ranges(classes["L"]), "number": ranges(classes["N"]),
              "space": ranges(classes["S"])}
    out = Path(__file__).resolve().parent / "unicode_classes.json"
    out.write_text(json.dumps(result))
    print({k: (len(v), len(ranges(v))) for k, v in classes.items()}, "tokenizers", tokenizers.__version__)
