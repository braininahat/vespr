"""A line-by-line Python transcription of spec/src/Json.antt, Files.antt and Safetensors.antt,
tested against Python's own json module and against the real GPT-2 files. It is a test of the
Spec, not part of anything proved: where the two disagree, the Spec is wrong or Python is.

Run: .venv/bin/python reference/spec_files.py
"""
import json
import random
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spec_tokenizer as ST

CHAR_BYTE = {}
for _b in range(255, -1, -1):
    CHAR_BYTE[ST.byte_char(_b)] = _b

ROOT = Path(__file__).resolve().parent.parent
WEIGHTS = ROOT / "weights" / "gpt2"

WS = {32, 9, 10, 13}


def skip_ws(s, i):
    while i < len(s) and s[i] in WS:
        i += 1
    return i


def after(k, s, i):
    return i + len(k) if s[i:i + len(k)] == k else None


def run_digits(s, i):
    j = i
    while j < len(s) and 48 <= s[j] <= 57:
        j += 1
    return j - i


def number_at(s, i):
    minus = 1 if after([45], s, i) is not None else 0
    i1 = i + minus
    il = 1 if after([48], s, i1) is not None else run_digits(s, i1)
    i2 = i1 + il
    f = 0
    if after([46], s, i2) is not None:
        r = run_digits(s, i2 + 1)
        f = 0 if r == 0 else r + 1
    i3 = i2 + f
    e = 0
    if i3 < len(s) and s[i3] in (101, 69):
        r = i3 + 1
        sl = 1 if r < len(s) and s[r] in (43, 45) else 0
        d = run_digits(s, r + sl)
        e = 0 if d == 0 else 1 + sl + d
    n = minus + il + f + e
    if il == 0:
        return None
    return ("num", tuple(s[i:i + n])), i + n


def hex_digit(c):
    if 48 <= c <= 57: return c - 48
    if 97 <= c <= 102: return c - 87
    if 65 <= c <= 70: return c - 55
    return None


def hex4(s, i):
    if i + 4 > len(s):
        return None
    ds = [hex_digit(c) for c in s[i:i + 4]]
    if None in ds:
        return None
    return ((ds[0] * 16 + ds[1]) * 16 + ds[2]) * 16 + ds[3], i + 4


SIMPLE = {34: 34, 92: 92, 47: 47, 98: 8, 102: 12, 110: 10, 114: 13, 116: 9}


def escape(s, i):
    if i >= len(s):
        return None
    c = s[i]
    if c in SIMPLE:
        return SIMPLE[c], i + 1
    if c != 117:
        return None
    hi = hex4(s, i + 1)
    if hi is None:
        return None
    if hi[0] < 55296 or 57344 <= hi[0]:
        return hi
    if 56320 <= hi[0]:
        return None
    j = after([92, 117], s, hi[1])
    if j is None:
        return None
    lo = hex4(s, j)
    if lo is None or not (56320 <= lo[0] < 57344):
        return None
    return 65536 + (hi[0] - 55296) * 1024 + (lo[0] - 56320), lo[1]


def chars(s, i):
    out = []
    fuel = len(s) - i
    while True:
        if fuel == 0 or i >= len(s):
            return None
        fuel -= 1
        c = s[i]
        if c == 34:
            return out, i + 1
        if c == 92:
            e = escape(s, i + 1)
            if e is None:
                return None
            out.append(e[0]); i = e[1]
        elif c < 32:
            return None
        else:
            out.append(c); i += 1


def value(f, s, i):
    if f == 0:
        return None
    f -= 1
    t = skip_ws(s, i)
    for word, v in (([110, 117, 108, 108], ("null",)), ([116, 114, 117, 101], ("bool", True)),
                    ([102, 97, 108, 115, 101], ("bool", False))):
        r = after(word, s, t)
        if r is not None:
            return v, skip_ws(s, r)
    if after([34], s, t) is not None:
        c = chars(s, t + 1)
        return None if c is None else (("str", tuple(c[0])), skip_ws(s, c[1]))
    if after([91], s, t) is not None:
        return elements_open(f, s, skip_ws(s, t + 1))
    if after([123], s, t) is not None:
        return members_open(f, s, skip_ws(s, t + 1))
    n = number_at(s, t)
    return None if n is None else (n[0], skip_ws(s, n[1]))


def elements_open(f, s, i):
    if f == 0:
        return None
    f -= 1
    r = after([93], s, i)
    if r is not None:
        return ("arr", ()), skip_ws(s, r)
    return elements(f, s, i)


def elements(f, s, i):
    vals = []
    while True:
        if f == 0:
            return None
        f -= 1
        v = value(f, s, i)
        if v is None:
            return None
        vals.append(v[0])
        r = after([93], s, v[1])
        if r is not None:
            return ("arr", tuple(vals)), skip_ws(s, r)
        r = after([44], s, v[1])
        if r is None:
            return None
        i = r


def members_open(f, s, i):
    if f == 0:
        return None
    f -= 1
    r = after([125], s, i)
    if r is not None:
        return ("obj", ()), skip_ws(s, r)
    return members(f, s, i)


def members(f, s, i):
    ms = []
    while True:
        if f == 0:
            return None
        f -= 1
        r = after([34], s, i)
        if r is None:
            return None
        key = chars(s, r)
        if key is None:
            return None
        r2 = after([58], s, skip_ws(s, key[1]))
        if r2 is None:
            return None
        v = value(f, s, r2)
        if v is None:
            return None
        ms.append((tuple(key[0]), v[0]))
        r4 = after([125], s, v[1])
        if r4 is not None:
            return ("obj", tuple(ms)), skip_ws(s, r4)
        r3 = after([44], s, v[1])
        if r3 is None:
            return None
        i = skip_ws(s, r3)


def parse(s):
    v = value(3 * (len(s) + 1), s, 0)
    if v is None or v[1] != len(s):
        return None
    return v[0]


def from_python(x):
    """Python's json value in the Spec's form, numbers by their text."""
    if x is None: return ("null",)
    if x is True or x is False: return ("bool", x)
    if isinstance(x, str): return ("str", tuple(ord(c) for c in x))
    if isinstance(x, list): return ("arr", tuple(from_python(v) for v in x))
    if isinstance(x, dict): return ("obj", tuple((tuple(ord(c) for c in k), from_python(v)) for k, v in x))
    return ("num", x)


def strip_numbers(v):
    """Numbers compared by value: the Spec keeps their text, Python their value."""
    t = v[0]
    if t == "num":
        return ("num", float("".join(map(chr, v[1]))) if isinstance(v[1], tuple) else float(v[1]))
    if t == "arr": return ("arr", tuple(strip_numbers(x) for x in v[1]))
    if t == "obj": return ("obj", tuple((k, strip_numbers(x)) for k, x in v[1]))
    return v


def python_parse(text):
    def no_constant(name):
        raise ValueError(name)
    try:
        x = json.loads(text, object_pairs_hook=lambda ps: dict.__new__(Pairs).__init__ or Pairs(ps),
                       parse_constant=no_constant, parse_float=str, parse_int=str)
    except (ValueError, RecursionError):
        return None
    return x


class Pairs(list):
    pass


def from_python_pairs(x):
    if x is None: return ("null",)
    if x is True or x is False: return ("bool", x)
    if isinstance(x, Pairs): return ("obj", tuple((tuple(ord(c) for c in k), from_python_pairs(v)) for k, v in x))
    if isinstance(x, list): return ("arr", tuple(from_python_pairs(v) for v in x))
    if isinstance(x, str) and getattr(x, "_num", False): return ("num", x)
    if isinstance(x, str): return ("str", tuple(ord(c) for c in x))
    raise TypeError(x)


class Num(str):
    _num = True


def py(text):
    def no_constant(name):
        raise ValueError(name)
    try:
        x = json.loads(text, object_pairs_hook=Pairs, parse_constant=no_constant,
                       parse_float=Num, parse_int=Num)
    except (ValueError, RecursionError):
        return None
    if any(0xD800 <= ord(c) <= 0xDFFF for c in walk_strings(x)):
        return "lone surrogate"
    return from_python_pairs(x)


def walk_strings(x):
    if isinstance(x, Pairs):
        for k, v in x:
            yield from k
            yield from walk_strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from walk_strings(v)
    elif isinstance(x, str) and not getattr(x, "_num", False):
        yield from x


def norm(v):
    if v is None or v == "lone surrogate":
        return v
    t = v[0]
    if t == "num": return ("num", tuple(map(ord, v[1])) if isinstance(v[1], str) else v[1])
    if t == "arr": return ("arr", tuple(norm(x) for x in v[1]))
    if t == "obj": return ("obj", tuple((k, norm(x)) for k, x in v[1]))
    return v


PIECES = ['{', '}', '[', ']', ',', ':', '"', '\\', 'u', 'd83d', 'dc0d', 'D800', '00e9', 'n', 't',
          '0', '1', '-', '.', 'e', 'E', '+', '9', ' ', '\n', '\t', 'null', 'true', 'false', 'a',
          'é', '🐍', '\x01', '"k"', '"v"', '01', '1.5', '-0', '2e10', '"\\n"', '"\\ud83d\\udc0d"',
          '"\\ud83d"', '"\\udc0d"', '[1,2]', '{"a":1}', '\x7f', '\r', '/', '"\\/"', '1e', '1.']


def random_text(rng):
    return "".join(rng.choice(PIECES) for _ in range(rng.randint(1, 14)))


def test_json(n=100000):
    rng = random.Random(7)
    bad = 0
    accepted = 0
    for k in range(n):
        if k % 3 == 0:
            # mostly well-formed: Python's own output, reshaped
            x = json.loads(json.dumps(json.loads(f'[{rng.randint(-5, 5)}, "x\\u00e9", {{"a": [true, null, 1.5e3]}}]')))
            text = json.dumps(x, indent=rng.choice([None, 1, 2]), ensure_ascii=rng.random() < 0.5)
        else:
            text = random_text(rng)
        cps = [ord(c) for c in text]
        mine = parse(cps)
        theirs = py(text)
        if theirs == "lone surrogate":
            ok = mine is None
        else:
            ok = norm(mine) == norm(theirs)
        accepted += mine is not None
        if not ok:
            bad += 1
            if bad <= 5:
                print("MISMATCH", repr(text), mine, theirs)
    print(f"json: {n} texts, {accepted} accepted by the Spec, {bad} mismatches")
    return bad


def le(bs):
    return int.from_bytes(bytes(bs), "little")


def test_files():
    # vocab.json and merges.txt read through the Spec give the tables that spec_tokenizer uses
    vtext = (WEIGHTS / "vocab.json").read_bytes()
    j = parse([ord(c) for c in vtext.decode("utf-8")])
    assert j[0] == "obj", "vocab.json is not an object"
    vocab = {}
    for key, v in j[1]:
        b = [CHAR_BYTE.get(c) for c in key]
        assert None not in b, key
        assert v[0] == "num"
        vid = int("".join(map(chr, v[1])))
        assert vid < 2**32, f"id {vid} of {key!r} is not below 2^32, so the Spec rejects vocab.json"
        vocab[tuple(b)] = vid
    ref_vocab, ref_ranks = ST.load_tables()
    assert vocab == ref_vocab, "vocab.json differs from the tokenizer test's reading"
    print(f"vocab.json: {len(vocab)} tokens, ids {min(vocab.values())}..{max(vocab.values())}")

    mtext = (WEIGHTS / "merges.txt").read_bytes().decode("utf-8")
    lines = [[ord(c) for c in l] for l in mtext.split("\n")]
    if lines and lines[0][:1] == [35]:
        lines = lines[1:]
    merges = []
    for l in lines:
        if not l:
            continue
        sp = [i for i, c in enumerate(l) if c == 32]
        assert len(sp) == 1 and 0 < sp[0] < len(l) - 1, l
        merges.append((tuple(CHAR_BYTE.get(c) for c in l[:sp[0]]), tuple(CHAR_BYTE.get(c) for c in l[sp[0] + 1:])))
    assert {m: i for i, m in reversed(list(enumerate(merges)))} == ref_ranks
    print(f"merges.txt: {len(merges)} merges, same ranks as the tokenizer test's reading")

    # safetensors: header, entries, and every weight moderate
    raw = (WEIGHTS / "model.safetensors").read_bytes()
    n = le(raw[:8])
    header = parse([ord(c) for c in raw[8:8 + n].decode("utf-8")])
    assert header[0] == "obj"
    entries = dict(header[1])
    data = raw[8 + n:]
    tensors = 0
    biggest = 0.0
    for key, e in entries.items():
        name = "".join(map(chr, key))
        if name == "__metadata__":
            continue
        fields = {"".join(map(chr, k)): v for k, v in e[1]}
        assert fields["dtype"] == ("str", tuple(map(ord, "F32")))
        shape = [int("".join(map(chr, d[1]))) for d in fields["shape"][1]]
        a, b = [int("".join(map(chr, d[1]))) for d in fields["data_offsets"][1]]
        count = 1
        for d in shape:
            count *= d
        assert b - a == 4 * count and b <= len(data)
        if name.endswith("attn.bias"):
            continue
        words = struct.unpack_from(f"<{count}I", data, a)
        assert all((u >> 23) & 255 <= 131 for u in words), name
        vals = struct.unpack_from(f"<{count}f", data, a)
        biggest = max(biggest, max(abs(v) for v in vals))
        tensors += 1
    print(f"model.safetensors: header {n} bytes, {tensors} tensors used, every weight moderate, largest {biggest:.3f}")


if __name__ == "__main__":
    test_files()
    sys.exit(1 if test_json() else 0)
