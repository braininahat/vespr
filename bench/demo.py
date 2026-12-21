"""Records a real terminal session with the Vespr binary and writes it as an animated SVG.

    python3 bench/demo.py BINARY [--out bench/demo.svg]

Each command really runs, from weights/gpt2, with the binary pinned to the performance cores.
The SVG replays it: a command appears, then its output and exit status appear after the time
the run actually took. Typing is not recorded; each command is shown whole after a fixed pause.
"""

import argparse
import os
import subprocess
import textwrap
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
W = ROOT / "weights" / "gpt2"
CORES = "0,2,4,6,10,12,14"

# (what the terminal shows, the stdin bytes, the arguments after the binary, a note)
SESSION = [
    ("echo -n 'Once upon a time' | vespr model.safetensors vocab.json merges.txt 64",
     b"Once upon a time", ["model.safetensors", "vocab.json", "merges.txt", "64"], None),
    ("head -c 300000 model.safetensors > cut.safetensors",
     None, None, "a weights file cut short"),
    ("echo -n 'Hi' | vespr cut.safetensors vocab.json merges.txt 8",
     b"Hi", ["cut.safetensors", "vocab.json", "merges.txt", "8"], None),
    ("printf '\\xff\\xfe' | vespr model.safetensors vocab.json merges.txt 8",
     b"\xff\xfe", ["model.safetensors", "vocab.json", "merges.txt", "8"], "a prompt that is not UTF-8"),
    ("echo -n 'x' | vespr model.safetensors vocab.json merges.txt 2000",
     b"x", ["model.safetensors", "vocab.json", "merges.txt", "2000"], "more tokens than GPT-2's 1,024-token context"),
]

MEANING = {0: "a faithful greedy continuation", 1: "a system call failed", 2: "too few arguments",
           3: "refused: the Spec allows a refusal for these inputs"}


def record(binary, tmp):
    out = []
    for shown, stdin, args, note in SESSION:
        if args is None:
            # the one shell step: make the truncated file
            (tmp / "cut.safetensors").write_bytes((W / "model.safetensors").read_bytes()[:300000])
            out.append({"shown": shown, "note": note, "text": "", "exit": None, "secs": 0.0})
            continue
        paths = [str(tmp / a) if a == "cut.safetensors" else (str(W / a) if not a.isdigit() else a) for a in args]
        t0 = time.perf_counter()
        p = subprocess.run(["taskset", "-c", CORES, binary, *paths], input=stdin, capture_output=True)
        secs = time.perf_counter() - t0
        out.append({"shown": shown, "note": note, "text": p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace"),
                    "exit": p.returncode, "secs": secs})
    return out


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def svg(rec):
    cols, lh, fs, padx, pady, cw = 104, 20, 14, 18, 44, 8.43
    lines = []  # (time it appears, kind, text)
    t = 0.6
    for r in rec:
        if r["note"]:
            lines.append((t, "note", "# " + r["note"]))
        lines.append((t, "cmd", r["shown"]))
        t += 0.9
        if r["exit"] is None:
            t += 0.3
            continue
        t += r["secs"]
        for para in r["text"].split("\n"):
            for w in (textwrap.wrap(para, cols) or ([""] if para else [])):
                lines.append((t, "out", w))
        lines.append((t, "exit", f"[exit {r['exit']}, {r['secs']:.2f} s: {MEANING.get(r['exit'], '')}]"))
        t += 1.2
    total = t + 4.0
    height = pady + lh * len(lines) + 6
    width = int(padx * 2 + cw * (cols + 2))
    css = [f"text{{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,'Liberation Mono',monospace;font-size:{fs}px;white-space:pre}}",
           ".cmd{fill:#efefef}.p{fill:#0aac23}.out{fill:#efefef}.note{fill:#9c9c9c}.exit{fill:#9c9c9c}",
           f".l{{opacity:0;animation:{total:.2f}s linear infinite}}"]
    body = []
    for i, (at, kind, text) in enumerate(lines):
        on = 100 * at / total
        css.append(f"@keyframes k{i}{{0%,{max(on - 0.01, 0):.2f}%{{opacity:0}}{on:.2f}%,100%{{opacity:1}}}}")
        y = pady + lh * i
        if kind == "cmd":
            body.append(f'<text class="l" style="animation-name:k{i}" x="{padx}" y="{y}"><tspan class="p">$ </tspan>'
                        f'<tspan class="cmd">{esc(text)}</tspan></text>')
        else:
            body.append(f'<text class="l {kind}" style="animation-name:k{i}" x="{padx}" y="{y}">{esc(text)}</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
            f'role="img" aria-label="A recorded terminal session running Vespr">\n<style>{"".join(css)}</style>\n'
            f'<rect width="{width}" height="{height}" rx="10" fill="#191919"/>\n'
            f'<circle cx="22" cy="18" r="6" fill="#ec4647"/><circle cx="42" cy="18" r="6" fill="#f2a600"/><circle cx="62" cy="18" r="6" fill="#00b894"/>\n'
            f'<text x="{width / 2:.0f}" y="23" text-anchor="middle" class="note">weights/gpt2: a recorded run, replayed at its real speed</text>\n'
            + "\n".join(body) + "\n</svg>\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("binary")
    ap.add_argument("--out", default=str(ROOT / "bench" / "demo.svg"))
    a = ap.parse_args()
    tmp = Path(os.environ.get("TMPDIR", "/tmp")) / "vespr-demo"
    tmp.mkdir(parents=True, exist_ok=True)
    rec = record(os.path.realpath(a.binary), tmp)
    (tmp / "cut.safetensors").unlink(missing_ok=True)
    Path(a.out).write_text(svg(rec))
    for r in rec:
        print(r["exit"], f"{r['secs']:.2f}s", r["shown"])
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
