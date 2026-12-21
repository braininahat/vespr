"""Renders the time-lapse page from committed records only (stdlib; no network, no JS).

  bench/render.py [--history DIR] [--rejections FILE] [--out FILE]

Reads DIR/*.json (default bench/history; accepted commits, ordered by `parent` links from the
oldest, falling back to time_utc) and rejections.jsonl (default DIR/../rejections.jsonl, or
DIR/rejections.jsonl when it exists), and writes one self-contained HTML page with hand-written
SVG (default DIR/../timelapse.html; for a fixture DIR, DIR/timelapse.html), and beside it a
static .svg picture of the same records for the README. No numbers are
hardcoded: everything shown comes from those files."""
import argparse
import html
import json
from pathlib import Path

SPEED = "#d9480f"
PROOF = "#8a94a6"
CODE = "#3b5b92"
REJ = "#b42318"
INK = "#1f2430"
GRID = "#e6e8ee"
W = 1200
LEFT, RIGHT = 80, 170


def load_history(d):
    recs = [json.loads(p.read_text()) for p in sorted(d.glob("*.json"))]
    by = {r["commit"]: r for r in recs}
    # Follow parent links from the oldest; whatever does not chain is placed by time.
    children = {}
    for r in recs:
        if r.get("parent") in by:
            children.setdefault(r["parent"], []).append(r)
    roots = sorted((r for r in recs if r.get("parent") not in by), key=lambda r: r["time_utc"])
    order, seen = [], set()

    def walk(r):
        while r and r["commit"] not in seen:
            seen.add(r["commit"])
            order.append(r)
            kids = sorted(children.get(r["commit"], []), key=lambda k: k["time_utc"])
            for extra in kids[1:]:
                walk(extra)
            r = kids[0] if kids else None

    for r in roots:
        walk(r)
    return order


def load_rejections(f):
    if not f.exists():
        return []
    return [json.loads(l) for l in f.read_text().splitlines() if l.strip()]


def nice_max(v):
    if v <= 0:
        return 1
    mag = 10 ** (len(str(int(v))) - 1)
    for m in (1, 1.5, 2, 3, 5, 10):
        if v <= m * mag:
            return m * mag
    return 10 * mag


def esc(s):
    return html.escape(str(s), quote=True)


def fmt(v):
    return f"{v:,.0f}" if v >= 100 else f"{v:,.2f}".rstrip("0").rstrip(".")


def render(hist, rejs):
    n = len(hist)
    plot_w = W - LEFT - RIGHT
    step = plot_w / max(n, 1)
    xc = lambda i: LEFT + step * (i + 0.5)
    # vertical layout
    top_y0, top_h = 70, 250
    rej_y = top_y0 + top_h + 26
    bot_y0, bot_h = rej_y + 60, 190
    lab_y = bot_y0 + bot_h + 18
    height = lab_y + 150
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height}" width="{W}" height="{height}" role="img" aria-label="Speed and proof effort per accepted commit">']

    def axis(y0, h, vmax, color, title, ticks=4):
        for t in range(ticks + 1):
            v = vmax * t / ticks
            y = y0 + h - h * t / ticks
            svg.append(f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}"/>')
            svg.append(f'<text x="{LEFT - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="12" fill="{color}">{fmt(v)}</text>')
        svg.append(f'<text x="{LEFT}" y="{y0 - 14}" font-size="13" font-weight="600" fill="{color}">{esc(title)}</text>')

    speeds = [r["tokens_per_second"] for r in hist]
    vmax = nice_max(max(speeds, default=1))
    axis(top_y0, top_h, vmax, SPEED, "tokens per second")
    ys = lambda v: top_y0 + top_h - top_h * v / vmax
    if n:
        d = ""
        for i, v in enumerate(speeds):
            x0, x1 = LEFT + step * i, LEFT + step * (i + 1)
            d += f"{'M' if i == 0 else 'L'}{x0:.1f},{ys(v):.1f} L{x1:.1f},{ys(v):.1f} "
        svg.append(f'<path d="{d}" fill="none" stroke="{SPEED}" stroke-width="2.5" stroke-linejoin="round"/>')
        area = d + f"L{LEFT + plot_w:.1f},{top_y0 + top_h} L{LEFT},{top_y0 + top_h} Z"
        svg.append(f'<path d="M{LEFT},{ys(speeds[0]):.1f} ' + area[1:] + f'" fill="{SPEED}" fill-opacity="0.07" stroke="none"/>')
    for i, r in enumerate(hist):
        v = r["tokens_per_second"]
        svg.append(f'<g><title>{esc(r["commit"][:8])} {esc(r["subject"])}: {fmt(v)} tokens/s</title>'
                   f'<circle cx="{xc(i):.1f}" cy="{ys(v):.1f}" r="5" fill="#fff" stroke="{SPEED}" stroke-width="2.5"/></g>')
        svg.append(f'<text x="{xc(i):.1f}" y="{ys(v) - 12:.1f}" text-anchor="middle" font-size="12" font-weight="600" fill="{SPEED}">{fmt(v)}</text>')

    # rejected attempts: small marks right after the accepted commit they were based on
    svg.append(f'<text x="{LEFT - 8}" y="{rej_y + 4}" text-anchor="end" font-size="12" fill="{REJ}">rejected</text>')
    svg.append(f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{rej_y}" y2="{rej_y}" stroke="{GRID}"/>')
    idx = {r["commit"]: i for i, r in enumerate(hist)}
    slots = {}
    for j in rejs:
        # base is usually the data commit on top of an accepted one, which has no record of its
        # own: then place the mark after the last commit recorded before the rejection
        i = idx.get(j.get("base"))
        if i is None:
            before = [k for k, r in enumerate(hist) if r.get("time_utc", "") <= j.get("time_utc", "")]
            i = before[-1] if before else n - 1
        k = slots.get(i, 0)
        slots[i] = k + 1
        cx = LEFT + step * (i + 0.5) + 16 + 14 * k
        cx = min(cx, LEFT + step * (i + 1) - 6) if k == 0 else cx
        tip = f'{j.get("stage", "")}: {j.get("reason", "")}  ({str(j.get("candidate", ""))[:8]}, {j.get("time_utc", "")})'
        svg.append(f'<g><title>{esc(tip)}</title><path d="M{cx - 5:.1f},{rej_y - 5} L{cx + 5:.1f},{rej_y + 5} M{cx + 5:.1f},{rej_y - 5} L{cx - 5:.1f},{rej_y + 5}" '
                   f'stroke="{REJ}" stroke-width="2" stroke-linecap="round"/><rect x="{cx - 8:.1f}" y="{rej_y - 9}" width="16" height="18" fill="#fff" fill-opacity="0.001"/></g>')

    # proof and code lines
    pl = [r.get("proof_lines", 0) for r in hist]
    cl = [r.get("code_lines", 0) for r in hist]
    lmax = nice_max(max(pl + cl, default=1))
    axis(bot_y0, bot_h, lmax, INK, "lines per commit", 4)
    yl = lambda v: bot_y0 + bot_h - bot_h * v / lmax
    for series, color, name, dash in ((pl, PROOF, "proof lines", ""), (cl, CODE, "code lines", "6 4")):
        if not series:
            continue
        pts = " ".join(f"{xc(i):.1f},{yl(v):.1f}" for i, v in enumerate(series))
        da = f' stroke-dasharray="{dash}"' if dash else ""
        svg.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2.5"{da}/>')
        for i, v in enumerate(series):
            svg.append(f'<g><title>{esc(name)}: {v:,}</title><circle cx="{xc(i):.1f}" cy="{yl(v):.1f}" r="3.5" fill="{color}"/></g>')
    # legend
    lx = W - RIGHT - 250
    svg.append(f'<line x1="{lx}" x2="{lx + 26}" y1="{bot_y0 - 18}" y2="{bot_y0 - 18}" stroke="{PROOF}" stroke-width="2.5"/>'
               f'<text x="{lx + 32}" y="{bot_y0 - 14}" font-size="12" fill="{INK}">proof lines</text>'
               f'<line x1="{lx + 120}" x2="{lx + 146}" y1="{bot_y0 - 18}" y2="{bot_y0 - 18}" stroke="{CODE}" stroke-width="2.5" stroke-dasharray="6 4"/>'
               f'<text x="{lx + 152}" y="{bot_y0 - 14}" font-size="12" fill="{INK}">code lines</text>')

    # commit labels (shared x axis)
    for i, r in enumerate(hist):
        x = xc(i)
        svg.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{top_y0}" y2="{bot_y0 + bot_h}" stroke="{GRID}" stroke-dasharray="2 4"/>')
        svg.append(f'<g transform="translate({x:.1f},{lab_y}) rotate(35)"><title>{esc(r["commit"])} {esc(r["subject"])}</title>'
                   f'<text font-size="12" fill="{INK}"><tspan font-family="ui-monospace,Menlo,monospace" font-weight="600">{esc(r["commit"][:7])}</tspan>'
                   f'<tspan dx="6" fill="#4a5163">{esc(r["subject"][:34])}</tspan></text></g>')
    svg.append("</svg>")

    if n:
        a, b = speeds[0], speeds[-1]
        mult = f"{b / a:.1f}×" if a else "n/a"
        head = (f"Tokens per second, first proved binary {fmt(a)} → last {fmt(b)}: <b>{esc(mult)}</b> "
                f"over {n - 1} accepted change{'s' if n != 2 else ''}, {len(rejs)} rejected attempt{'s' if len(rejs) != 1 else ''}.")
    else:
        head = "No accepted commits yet."
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Vespr time-lapse</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{{font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:{INK};margin:0;padding:32px 24px;background:#fff}}
main{{max-width:{W}px;margin:0 auto}}
h1{{font-size:22px;margin:0 0 6px}}
p.head{{font-size:17px;margin:0 0 4px}}
p.head b{{color:{SPEED}}}
p.sub{{font-size:13px;color:#5b6377;margin:0 0 18px}}
svg{{display:block;max-width:100%;height:auto}}
</style></head><body><main>
<h1>Vespr: how it got fast</h1>
<p class="head">{head}</p>
<p class="sub">One step per accepted commit. Every accepted commit passed the gate: zero open goals, Spec and contract unchanged, no axiom added, correct output, faster. Hover a mark for details. Rendered only from bench/history and bench/rejections.jsonl.</p>
{chr(10).join(svg)}
</main></body></html>
"""


def rejection_slots(hist, rejs):
    """For each rejection, the index of the accepted commit it was based on (see render)."""
    idx = {r["commit"]: i for i, r in enumerate(hist)}
    out = []
    for j in rejs:
        i = idx.get(j.get("base"))
        if i is None:
            before = [k for k, r in enumerate(hist) if r.get("time_utc", "") <= j.get("time_utc", "")]
            i = before[-1] if before else len(hist) - 1
        out.append(i)
    return out


def readme_svg(hist, rejs):
    """A static picture for the README (GitHub shows SVG files as images: no hover, no script).
    Two panels with one scale each: speed on a log scale, then proof lines."""
    import math
    BG, TXT, TXT2, GRD, BLUE, ORANGE = "#ffffff", "#191919", "#666666", "#e4e4e4", "#257de0", "#f47230"
    WW, L, R = 960, 70, 30
    n = len(hist)
    if not n:
        return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WW} 60"><text x="20" y="34">No accepted commits yet.</text></svg>'
    step = (WW - L - R) / n
    xc = lambda i: L + step * (i + 0.5)
    speeds = [r["tokens_per_second"] for r in hist]
    proof = [r.get("proof_lines", 0) for r in hist]
    tried = [j for j in rejs if j.get("stage") != "agent"]  # "agent": the round ended with no commit
    a, peak = speeds[0], max(speeds)
    lo = 10 ** math.floor(math.log10(min(speeds)))
    hi = 10 ** math.ceil(math.log10(peak * 1.3))
    t1, h1 = 92, 260
    ys = lambda v: t1 + h1 - h1 * (math.log10(v) - math.log10(lo)) / (math.log10(hi) - math.log10(lo))
    rj = t1 + h1 + 34
    t2, h2 = rj + 62, 120
    pmax = nice_max(max(proof))
    yp = lambda v: t2 + h2 - h2 * v / pmax
    lab = t2 + h2 + 16
    H = lab + 64
    f = 'font-family="system-ui,-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif"'
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WW} {H}" width="{WW}" height="{H}" {f} role="img" '
         f'aria-label="Tokens per second and proof lines for each accepted commit">',
         f'<rect width="{WW}" height="{H}" fill="{BG}"/>',
         f'<text x="{L}" y="30" font-size="17" font-weight="600" fill="{TXT}">How an unattended agent made Vespr fast, one proved commit at a time</text>',
         f'<text x="{L}" y="52" font-size="13" fill="{TXT2}">First proved binary {fmt(a)} tokens/s, best {fmt(peak)}: {peak / a:,.0f}× over {n - 1} further commits, '
         f'each re-proved by the gate; {len(tried)} attempts rejected.</text>',
         f'<text x="{L}" y="{t1 - 14}" font-size="13" font-weight="600" fill="{TXT}">Tokens per second (log scale)</text>']
    d = 1
    while d <= hi:
        if d >= lo:
            y = ys(d)
            o.append(f'<line x1="{L}" x2="{WW - R}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRD}"/>'
                     f'<text x="{L - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="12" fill="{TXT2}">{fmt(d)}</text>')
        d *= 10
    if lo < 1:
        d = lo
        while d < 1:
            y = ys(d)
            o.append(f'<line x1="{L}" x2="{WW - R}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRD}"/>'
                     f'<text x="{L - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="12" fill="{TXT2}">{fmt(d)}</text>')
            d *= 10
    pts = " ".join(f"{xc(i):.1f},{ys(v):.1f}" for i, v in enumerate(speeds))
    o.append(f'<polyline points="{pts}" fill="none" stroke="{BLUE}" stroke-width="2" stroke-linejoin="round"/>')
    for i, v in enumerate(speeds):
        o.append(f'<circle cx="{xc(i):.1f}" cy="{ys(v):.1f}" r="4" fill="{BLUE}" stroke="{BG}" stroke-width="2"/>')
    ip = speeds.index(peak)
    for i in sorted({0, ip, n - 1}):
        anchor = "start" if i == 0 else "end" if i == n - 1 else "middle"
        dx = 8 if i == 0 else -2 if i == n - 1 else 0
        dy = -12 if i != n - 1 or ip == n - 1 else 20
        o.append(f'<text x="{xc(i) + dx:.1f}" y="{ys(speeds[i]) + dy:.1f}" text-anchor="{anchor}" font-size="12" font-weight="600" fill="{TXT}">{fmt(speeds[i])}</text>')
    o.append(f'<text x="{L - 8}" y="{rj + 4}" text-anchor="end" font-size="12" fill="{TXT2}">rejected</text>'
             f'<line x1="{L}" x2="{WW - R}" y1="{rj}" y2="{rj}" stroke="{GRD}"/>')
    count = {}
    for i in rejection_slots(hist, tried):
        count[i] = count.get(i, 0) + 1
    for i, c in count.items():
        for k in range(min(c, 3)):
            cx, cy = xc(i) - 7 + 7 * k, rj
            o.append(f'<path d="M{cx - 3:.1f},{cy - 3:.1f} L{cx + 3:.1f},{cy + 3:.1f} M{cx + 3:.1f},{cy - 3:.1f} L{cx - 3:.1f},{cy + 3:.1f}" '
                     f'stroke="{TXT2}" stroke-width="1.5" stroke-linecap="round"/>')
        if c > 3:
            o.append(f'<text x="{xc(i)}" y="{rj + 17}" text-anchor="middle" font-size="11" fill="{TXT2}">{c}</text>')
    o.append(f'<text x="{L}" y="{t2 - 14}" font-size="13" font-weight="600" fill="{TXT}">Lines of proof in the repository</text>')
    for t in range(6):
        v = pmax * t / 5
        y = yp(v)
        o.append(f'<line x1="{L}" x2="{WW - R}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRD}"/>'
                 f'<text x="{L - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="12" fill="{TXT2}">{fmt(v)}</text>')
    pts = " ".join(f"{xc(i):.1f},{yp(v):.1f}" for i, v in enumerate(proof))
    o.append(f'<polyline points="{pts}" fill="none" stroke="{ORANGE}" stroke-width="2" stroke-linejoin="round"/>')
    for i, v in enumerate(proof):
        o.append(f'<circle cx="{xc(i):.1f}" cy="{yp(v):.1f}" r="4" fill="{ORANGE}" stroke="{BG}" stroke-width="2"/>')
    for i in sorted({0, n - 1}):
        anchor = "start" if i == 0 else "end"
        o.append(f'<text x="{xc(i) + (8 if i == 0 else -2):.1f}" y="{yp(proof[i]) - 12:.1f}" text-anchor="{anchor}" font-size="12" font-weight="600" fill="{TXT}">{fmt(proof[i])}</text>')
    for i, r in enumerate(hist):
        o.append(f'<text transform="translate({xc(i) - 3:.1f},{lab}) rotate(50)" font-size="11" fill="{TXT2}" '
                 f'font-family="ui-monospace,SFMono-Regular,Menlo,Consolas,monospace">{esc(r["commit"][:7])}</text>')
    o.append(f'<text x="{WW - R}" y="{H - 8}" text-anchor="end" font-size="11" fill="{TXT2}">Drawn by bench/render.py from bench/history and bench/rejections.jsonl only.</text>')
    o.append("</svg>")
    return "\n".join(o) + "\n"


def main():
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", default=str(here / "history"))
    ap.add_argument("--rejections")
    ap.add_argument("--out")
    a = ap.parse_args()
    hd = Path(a.history)
    default_hist = hd.resolve() == (here / "history").resolve()
    if a.rejections:
        rf = Path(a.rejections)
    else:
        rf = hd / "rejections.jsonl" if (hd / "rejections.jsonl").exists() else hd.parent / "rejections.jsonl"
        if not default_hist and (hd / "rejections.jsonl").exists():
            rf = hd / "rejections.jsonl"
    out = Path(a.out) if a.out else (hd.parent / "timelapse.html" if default_hist else hd / "timelapse.html")
    hist, rejs = load_history(hd), load_rejections(rf)
    out.write_text(render(hist, rejs))
    print(f"wrote {out}")
    pic = out.with_suffix(".svg")
    pic.write_text(readme_svg(hist, rejs))
    print(f"wrote {pic}")


if __name__ == "__main__":
    main()
