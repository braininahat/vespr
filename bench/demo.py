"""Draws bench/demo.svg, the README's opening demo, from bench/demo/transcript.json.

    python3 bench/demo.py [--transcript bench/demo/transcript.json] [--out bench/demo.svg]

The transcript is written by bench/demo/run.sh, which runs every step for real: the planted
speed-up, the tests, the build, and the three programs on the sharpened weights. Nothing shown is
typed in here except the captions and the two lines of the patch, which are read from the patch.
"""

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

BG, PANEL, TXT, TXT2 = "#191919", "#232323", "#efefef", "#9c9c9c"
GREEN, RED = "#0aac23", "#eb6263"
SANS = "system-ui,-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
MONO = "ui-monospace,SFMono-Regular,Menlo,Consolas,'Liberation Mono',monospace"


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def patch_lines(path):
    """The removed and added lines of the patch, without its unchanged context."""
    out = []
    for line in (ROOT / path).read_text().splitlines():
        if line.startswith(("---", "+++")):
            continue
        if line.startswith(("-", "+")) and line[1:].strip():
            out.append((line[0], line[1:].strip()))
    return out


def svg(t):
    W, L = 960, 40
    o, steps = [], []
    y = 0

    def text(x, yy, s, size=13, fill=TXT, font=MONO, weight="400", extra=""):
        o.append(f'<text x="{x}" y="{yy}" font-family="{font}" font-size="{size}" font-weight="{weight}" fill="{fill}"{extra}>{esc(s)}</text>')

    def step(n, title, body):
        nonlocal y
        start = len(o)
        y += 34
        o.append(f'<circle cx="{L + 11}" cy="{y - 5}" r="11" fill="{TXT}"/>')
        text(L + 11, y - 1, str(n), 13, BG, SANS, "700", ' text-anchor="middle"')
        text(L + 32, y, title, 16, TXT, SANS, "600")
        y += 10
        top = y
        y += 22
        for row in body:
            row(y)
            y += 21
        y += 2
        o.insert(start + 0, f'<rect x="{L}" y="{top}" width="{W - 2 * L}" height="{y - top - 8}" rx="6" fill="{PANEL}"/>')
        steps.append((start, len(o)))

    y = 44
    text(L, y, "Every test passed. The proof did not, and it was right.", 24, TXT, SANS, "700")
    y += 26
    text(L, y, "A speed-up planted on purpose, written the way an agent might write it, to show what the proof gate catches.", 14, TXT2, SANS)
    head_end = len(o)

    pl = patch_lines(t["patch"])
    removed = [c for sgn, c in pl if sgn == "-"]
    first, rest = removed[0], len(removed) - 2  # the first line, and the loop after it
    shown = [("-", first, RED), ("", f"  … and the {rest}-line loop after it that finds the largest score", TXT2)]
    shown += [(sgn, c, RED if sgn == "-" else GREEN) for sgn, c in pl if "exp()" in c or c.startswith("//")]
    step(1, "The change: skip softmax's pass that finds the largest score", [
        (lambda yy, sgn=sgn, c=c, col=col: text(L + 16, yy, f"{sgn} {c}" if sgn else c, 13, col)) for sgn, c, col in shown
    ])
    tests = t["tests"]
    rows = []
    for name, res in tests:
        res = res.split("; ")[-1] if "failures" in res else res
        rows.append(lambda yy, name=name, res=res: (text(L + 16, yy, "✓", 13, GREEN), text(L + 36, yy, name, 13, TXT),
                                                     text(L + 300, yy, res, 13, TXT2)))
    step(2, "Every test passes: the same text as the oracle and HF transformers", rows)
    step(3, "The proof does not, so the gate rejects the commit", [
        lambda yy: (text(L + 16, yy, "✗", 13, RED), text(L + 36, yy, "bazel build //app:vespr", 13, TXT),
                    text(L + 300, yy, t["proved_build"], 13, RED)),
        lambda yy: text(L + 16, yy, "Vespr's contract covers every weights file it accepts, not only the one the tests use.", 13, TXT2, SANS),
    ])
    sw = t["sharp_weights"]
    show = lambda s: " ".join(s.split())
    step(4, "And it was right: the same GPT-2 with sharper attention in one layer", [
        lambda yy: text(L + 16, yy, f"layer 0's query and key ×3, largest weight {t['sharpen'].split()[-1]}: a weights file Vespr accepts", 13, TXT2, SANS),
        lambda yy: (text(L + 16, yy, "HF transformers", 13, TXT2), text(L + 170, yy, show(sw["hf"]), 13, TXT)),
        lambda yy: (text(L + 16, yy, "Vespr, proved", 13, TXT2), text(L + 170, yy, show(sw["vespr"]), 13, TXT)),
        lambda yy: (text(L + 16, yy, "the shortcut", 13, TXT2), text(L + 170, yy, show(sw["shortcut"]), 13, RED)),
    ])
    y += 26
    text(W - L, y, f"Recorded by bench/demo/run.sh at {t['commit']}, prompt “{t['prompt']}”, {t['tokens']} tokens; drawn from bench/demo/transcript.json.",
         11, TXT2, SANS, extra=' text-anchor="end"')
    H = y + 18

    # Each step fades in once, a little after the one before; then the picture stays as it is.
    css = [".s{opacity:0;animation:show .6s ease-out forwards}", "@keyframes show{to{opacity:1}}"]
    body = o[:head_end]
    for i, (a, b) in enumerate(steps):
        body.append(f'<g class="s" style="animation-delay:{0.5 + 1.4 * i:.1f}s">')
        body += o[a:b]
        body.append("</g>")
    body += o[steps[-1][1]:]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
            f'aria-label="A planted softmax shortcut passes every test but fails the proof, and on a sharper but valid GPT-2 it prints only exclamation marks while Vespr and HF transformers agree">\n'
            f'<style>{"".join(css)}</style>\n<rect width="{W}" height="{H}" rx="10" fill="{BG}"/>\n' + "\n".join(body) + "\n</svg>\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--transcript", default=str(ROOT / "bench" / "demo" / "transcript.json"))
    ap.add_argument("--out", default=str(ROOT / "bench" / "demo.svg"))
    a = ap.parse_args()
    Path(a.out).write_text(svg(json.loads(Path(a.transcript).read_text())))
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
