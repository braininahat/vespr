"""A line-by-line Python transcription of spec/src/Tokenizer.antt, to test the Spec itself
against Hugging Face's GPT-2 tokenizer on many strings. If the two ever differ, the Spec is wrong
(or the reference is), and the binary, proved against the Spec, would inherit it."""
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
U = json.loads((ROOT / "reference" / "unicode_classes.json").read_text())


def in_ranges(rs, c):
    return any(a <= c <= b for a, b in rs)


def is_letter(c): return in_ranges(U["letter"], c)
def is_number(c): return in_ranges(U["number"], c)
def is_space(c): return in_ranges(U["space"], c)
def is_other(c): return not (is_letter(c) or is_number(c) or is_space(c))


def run(p, s):
    n = 0
    for c in s:
        if not p(c):
            break
        n += 1
    return n


CONTRACTIONS = [[39, 115], [39, 116], [39, 114, 101], [39, 118, 101], [39, 109], [39, 108, 108], [39, 100]]


def contraction(s):
    for k in CONTRACTIONS:
        if s[:len(k)] == k:
            return len(k)
    return 0


def spaced_run(p, s):
    if not s:
        return 0
    if s[0] == 32 and run(p, s[1:]) > 0:
        return 1 + run(p, s[1:])
    return run(p, s)


def space_run(s):
    k = run(is_space, s)
    if k == 0:
        return 0
    if k == len(s):
        return k
    return k - 1 if k >= 2 else 1


def piece_length(s):
    for n in [contraction(s), spaced_run(is_letter, s), spaced_run(is_number, s),
              spaced_run(is_other, s), space_run(s)]:
        if n != 0:
            return n
    return 0


def pieces(s):
    out = []
    while s:
        n = piece_length(s) or 1
        out.append(s[:n]); s = s[n:]
    return out


def byte_char(b):
    if 33 <= b <= 126 or 161 <= b <= 172 or 174 <= b <= 255:
        return b
    if b <= 32:
        return 256 + b
    if 127 <= b <= 160:
        return 256 + b - 94
    return 256 + 67  # 173


def load_tables():
    char_byte = {byte_char(b): b for b in range(256)}
    to_bytes = lambda text: tuple(char_byte[ord(ch)] for ch in text)
    vocab = {to_bytes(k): v for k, v in json.loads((ROOT / "weights/gpt2/vocab.json").read_text()).items()}
    lines = (ROOT / "weights/gpt2/merges.txt").read_text(encoding="utf-8").split("\n")[1:]
    ranks = {}
    for i, line in enumerate(l for l in lines if l):
        a, b = line.split(" ")
        ranks.setdefault((to_bytes(a), to_bytes(b)), i)
    return vocab, ranks


def bpe(ranks, word):
    word = [(b,) for b in word]
    for _ in range(len(word)):
        best = None
        for x, y in zip(word, word[1:]):
            r = ranks.get((x, y))
            if r is not None and (best is None or r < best[0]):
                best = (r, x, y)
        if best is None:
            break
        _, a, b = best
        out, i = [], 0
        while i < len(word):
            if i + 1 < len(word) and word[i] == a and word[i + 1] == b:
                out.append(a + b); i += 2
            else:
                out.append(word[i]); i += 1
        word = out
    return word


def encode(vocab, ranks, text):
    ids = []
    for p in pieces([ord(ch) for ch in text]):
        for sym in bpe(ranks, "".join(map(chr, p)).encode("utf-8")):
            ids.append(vocab[sym])
    return ids


def corpus(n, seed=0):
    rng = random.Random(seed)
    prompts = json.loads((ROOT / "reference" / "prompts.json").read_text())
    alphabet = (list(" \t\n\r  'sStTrRevVmMlLdD0123456789!?.,;:-_()[]{}\"\\/#@$%^&*+=<>|~`")
                + ["é", "ü", "ß", "ñ", "Ω", "π", "Ж", "中", "文", "日", "本", "한", "ال", "١", "٢", "Ⅻ", "½",
                   "🐍", "👍🏽", "\u200d", "\u0301", "\u00a0", "\u3000", "\u2028", "ﬁ", "\U0001d400"])
    out = list(prompts)
    for _ in range(n):
        out.append("".join(rng.choice(alphabet) for _ in range(rng.randint(1, 40))))
    words = (ROOT / "reference" / "gpt2_ref.py").read_text()
    out.append(words)
    return out


if __name__ == "__main__":
    from transformers import GPT2TokenizerFast
    hf = GPT2TokenizerFast.from_pretrained(str(ROOT / "weights" / "gpt2"))
    vocab, ranks = load_tables()
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20000
    bad = 0
    texts = corpus(n)
    for t in texts:
        a, b = encode(vocab, ranks, t), hf.encode(t)
        if a != b:
            bad += 1
            if bad <= 5:
                print("MISMATCH", repr(t), a, b)
    print(f"{len(texts)} texts, {bad} mismatches")
    sys.exit(1 if bad else 0)
