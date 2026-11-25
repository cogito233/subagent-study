#!/usr/bin/env python3
"""fig_case_structure_delta (v1, 2026-10-25): appendix case study "Code structure: single agent vs subagents vs the
upstream program" on delta. One treemap per program: each rectangle is one product-code file, its area the file's
share of the program's lines (lizard NLOC). Rows: GPT-5.6 Sol and GPT-6.1 Sol; columns: Single-Extended at equal cost,
Multi-Extended final, and the upstream Rust program (shown once, it is the same in both rows).
Multi-Extended files are filled by who wrote their lines (line-level last-writer attribution, u3 blame):
subagents (orange), main agent (dark brown), not attributable (pale; script-generated tables, GPT-6.1 Sol only).

Snapshots: exactly those of tab:structure_long (artifacts/analysis/structmetrics_long_20261020/selections.json):
  GPT-5.6 Sol  Single-Ext. solo/gpt-5.6-sol/codex20h-nudged-20260921 s01-final ($260, 75.2)
               Multi-Ext.  speedmax/gpt-5.6-sol/codex20h-speedmax-r2-20260925 s01-final ($1,201, 91.5)
  GPT-6.1 Sol  Single-Ext. solo/gpt-6.1-sol/g61rq3-single-r1-20261013 s02-final ($324, 83.9)
               Multi-Ext.  speedmax/gpt-6.1-sol/g61rq3-max-r1-20261013 s01-final ($326, 94.1 = 3.2 h snapshot)
Data:
  artifacts/analysis/case_structure_delta_20261025/perfile_delta.jsonl  (perfile_driver.py on the unchanged
      structmetrics_20261019/metrics_remote.py; per-file sums reproduce snap_metrics.jsonl and oracle.csv exactly)
  artifacts/traj/out/u3_blame_1016/cells/*delta*.json                   (per-file authorship, same commits)
Palette: Single #4C78A8, Multi #F58518, main agent #8C3A0E, upstream grey (as the other paper figures).
Run from the repository root:
    .venv/bin/python paper/venue-issta/scripts/fig_case_structure_delta_20261025_v1.py
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

ROOT = Path(__file__).resolve().parents[3]
SEL = ROOT / "artifacts/analysis/structmetrics_long_20261020/selections.json"
PERFILE = ROOT / "artifacts/analysis/case_structure_delta_20261025/perfile_delta.jsonl"
BLAME = ROOT / "artifacts/traj/out/u3_blame_1016/cells"
BLAME_CELLS = {
    "5.6": "programbench-codex__speedmax__gpt-5.6-sol__codex20h-speedmax-r2-20260925__dandavison__delta.acd758f.json",
    "6.1": "programbench-codex__speedmax__gpt-6.1-sol__g61rq3-max-r1-20261013__dandavison__delta.acd758f.json",
}
OUT = ROOT / "paper/venue-issta/figures"
STEM = "fig_case_structure_delta_20261025_v2"

BLUE, ORANGE, MAINC, PALE = "#4C78A8", "#F58518", "#8C3A0E", "#FBD3A6"
GREY, INK, INK2 = "#A8A8A8", "#222222", "#555555"
FS = 7
plt.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
                     "font.size": FS, "pdf.fonttype": 42, "savefig.facecolor": "white"})


# ---------------- squarified treemap (Bruls et al. 2000) ----------------
def _worst(row, w):
    s = sum(row)
    return max(max(w * w * r / (s * s), (s * s) / (w * w * r)) for r in row)


def squarify(values, x, y, w, h):
    """values sorted descending, sum == w*h. Returns [(x, y, w, h)] in input order."""
    rects = []; vals = list(values)
    while vals:
        short = min(w, h); row = [vals[0]]; i = 1
        while i < len(vals) and _worst(row + [vals[i]], short) <= _worst(row, short):
            row.append(vals[i]); i += 1
        s = sum(row)
        if w >= h:   # lay the row as a column on the left
            cw = s / h; yy = y
            for r in row:
                rects.append((x, yy, cw, r / cw)); yy += r / cw
            x += cw; w -= cw
        else:        # lay the row along the top
            rh = s / w; xx = x
            for r in row:
                rects.append((xx, y + h - rh, r / rh, rh)); xx += r / rh
            h -= rh
        vals = vals[i:]
    return rects


def load():
    pf = {(d["gen"], d["role"]): d for d in map(json.loads, open(PERFILE))}
    blame = {g: json.load(open(BLAME / f))["files"] for g, f in BLAME_CELLS.items()}
    return pf, blame


def author_split(b):
    """lines by main agent / subagents / not attributable, from a u3-blame per-file dict."""
    last = (b or {}).get("last", {})
    main = sum(v for k, v in last.items() if k.startswith("root"))
    sub = sum(v for k, v in last.items() if k.startswith("sub"))
    return main, sub, last.get("unattr", 0)


def stats(files):
    loc = sum(f["nloc"] for f in files); nf = sum(f["n_func"] for f in files)
    return dict(n=len(files), loc=loc, ccn=sum(f["ccn_sum"] for f in files) / nf,
                top=files[0]["nloc"] / loc, top_name=files[0]["path"].split("/")[-1])


def draw(ax, files, color, blame=None):
    files = sorted(files, key=lambda f: -f["nloc"])
    tot = sum(f["nloc"] for f in files)
    rects = squarify([f["nloc"] / tot for f in files], 0, 0, 1, 1)
    for f, (x, y, w, h) in zip(files, rects):
        if blame is None:
            ax.add_patch(Rectangle((x, y), w, h, facecolor=color, edgecolor="white", lw=0.6))
            continue
        main, sub, un = author_split(blame.get(f["path"]))
        s = main + sub + un or 1
        # stacked bottom-up inside the file: main agent, subagents, not attributable
        yy = y
        for part, c in ((main, MAINC), (sub, ORANGE), (un, PALE)):
            hh = h * part / s
            if hh > 0:
                ax.add_patch(Rectangle((x, yy), w, hh, facecolor=c, edgecolor="none", lw=0))
            yy += hh
        ax.add_patch(Rectangle((x, y), w, h, facecolor="none", edgecolor="white", lw=0.6))
    ax.add_patch(Rectangle((0, 0), 1, 1, facecolor="none", edgecolor=INK2, lw=0.5))
    ax.set_xlim(-0.005, 1.005); ax.set_ylim(-0.005, 1.005); ax.set_aspect("equal"); ax.axis("off")
    # label only the largest file, when it holds a large share
    x, y, w, h = rects[0]; st = stats(files)
    if st["top"] >= 0.5:
        ax.text(x + w / 2, y + h / 2, f"{st['top_name']}\n{st['top']:.0%} of lines", ha="center", va="center",
                fontsize=FS, color="white")


def caption(ax, files):
    st = stats(files)
    ax.text(0.5, -0.06, f"{st['n']} file{'s' if st['n'] > 1 else ''} \u00b7 CCN {st['ccn']:.1f}",
            ha="center", va="top", fontsize=FS, color=INK, transform=ax.transAxes)


def main():
    # v2 (owner 10-25: v1 too busy): one row of five equal squares, Multi-Extended in one colour (authorship is in
    # the text), one label line per square, group headers per generation.
    pf, blame = load()
    W, H = 5.5, 1.75; side = 0.86; gap = 0.13; ggap = 0.34
    fig = plt.figure(figsize=(W, H))
    y0 = 0.30
    xs = []; x = 0.08
    for k in range(5):
        xs.append(x); x += side + (ggap if k in (1, 3) else gap)
    def axes(x):
        return fig.add_axes([x / W, y0 / H, side / W, side / H])
    panels = [(("5.6", "S_eqc"), BLUE, "Single-Ext."), (("5.6", "M"), ORANGE, "Multi-Ext."),
              (("6.1", "S_eqc"), BLUE, "Single-Ext."), (("6.1", "M"), ORANGE, "Multi-Ext."),
              (("oracle", "oracle"), GREY, "")]
    for x, (key, c, lab) in zip(xs, panels):
        files = pf[key]["files"]
        a = axes(x); draw(a, files, c); caption(a, files)
        a.text(0.5, 1.04, lab, ha="center", va="bottom", fontsize=FS, color=c if c != GREY else "#6E6E6E",
               fontweight="bold", transform=a.transAxes)
    yt = y0 + side + 0.24
    for i, t in ((0, "GPT-5.6 Sol"), (2, "GPT-6.1 Sol"), (4, "Upstream (Rust)")):
        xm = (xs[i] + (xs[i + 1] if i < 4 else xs[i]) + side) / 2
        fig.text(xm / W, yt / H, t, ha="center", va="bottom", fontsize=FS + 0.5, color=INK)
        if i < 4:
            fig.add_artist(plt.Line2D([xs[i] / W, (xs[i + 1] + side) / W], [(yt - 0.03) / H] * 2, color=INK2, lw=0.5))
    for ext in ("pdf", "png"):
        fig.savefig(OUT / f"{STEM}.{ext}", dpi=300)


if __name__ == "__main__":
    main()
