"""v4_20261109 (auditfix fold, not yet adopted): copy of fig_gain_by_difficulty_strip_20261105_v4.py reading
artifacts/analysis/supp30_auditfold_20261109 (PB jp2a single-test reruns folded); output fig_gain_by_difficulty_strip_v4_20261109."""
#!/usr/bin/env python3
"""v4 (11-05): copy of fig_gain_by_difficulty_strip_20261104_v3.py regenerated from the 11-05 re-scored out_rq1_pertask_30_<run>_lostws.csv;
the grey-band legend entry reads "$\\pm$5 points" (was "within $\\pm$5, rerun variation"; rerun variation is now about 7). Otherwise unchanged.
--- v3 docstring ---
v3 (11-04): copy of fig_gain_by_difficulty_strip_20261103_v2.py (kept) reading the per-task files of the 11-04 lost-final-workspace
rescore (out_rq1_pertask_30_<run>_lostws.csv: GPT-6.1 Sol elfcat / errcheck Multi finals re-scored from the agent's last commit);
layout, statistics and style unchanged.
Figure (RQ1, owner 11-03, v2 "the figure is a bit ugly"): per-task gain of Multi (Same Subagent) over Single on the
30 random ProgramBench tasks, as dot strips. v2 layout: one block per model generation, inside it the hard strip
directly above the easy-and-medium strip, so the two medians a reader must compare sit next to each other; the median
of each strip is also printed in a column on the right. Mean (diamond) and median (bar) marked; dots coloured by sign
(orange = Multi ahead by more than 5, blue = Single ahead by more than 5, grey = within rerun variation), the same
orange/blue as Single vs Multi elsewhere in the paper. Values beyond the axis are drawn as a small triangle at the edge
with their value printed, so they are visible without stretching the axis.
Data: artifacts/analysis/supp30_20261103/out_rq1_pertask_30_<run>.csv (supp30_rq1.py; final scores, full hung-test
correction). GPT-5.6 Sol = run 2 (the runs of Tables 3 and 4). Tasks without a scored final in a run are skipped.
Same data and statistics as fig_gain_by_difficulty_strip_20261103_v1.py (v1 is kept)."""
import csv, statistics as st
from pathlib import Path
import matplotlib; matplotlib.use("agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "artifacts/analysis/supp30_auditfold_20261109"
OUT = Path(__file__).resolve().parents[1] / "figures"
RUNS = [("GPT-5.6 Sol", "PB-5.6-r2"), ("GPT-6 Sol", "PB-6"), ("GPT-6.1 Sol", "PB-6.1")]
GROUPS = [("hard", "Hard (10)"), ("other", "Easy/med. (20)")]
XLO, XHI = -32, 42                      # dots beyond this are drawn at the edge as triangles with the value printed
ORANGE, BLUE, NEUTRAL = "#F58518", "#4C78A8", "#B5B5B5"
INK, INK2, INK3, BAND, RULE = "#222222", "#555555", "#8A8A8A", "#EBEBEB", "#D5D5D5"
PITCH, HALF = 1.0, 0.24                 # vertical distance between generations; strip offset from the block centre


def load(run):
    out = {"hard": [], "other": []}
    for r in csv.DictReader(open(DATA / f"out_rq1_pertask_30_{run}_lostws.csv")):
        try:
            g = float(r["Same"]) - float(r["Single"])
        except ValueError:
            continue
        out["hard" if r["difficulty"] == "hard" else "other"].append(g)
    return out


plt.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
                     "font.size": 7.2, "axes.linewidth": 0.6, "pdf.fonttype": 42, "axes.unicode_minus": False})
cm = 1 / 2.54
fig, ax = plt.subplots(figsize=(13.9 * cm, 4.4 * cm))
fig.subplots_adjust(left=0.205, right=0.925, top=0.86, bottom=0.21)

ax.axvspan(-5, 5, color=BAND, lw=0, zorder=0)
ax.axvline(0, color=INK3, lw=0.6, zorder=1)
stats = []
for k, (name, run) in enumerate(RUNS):
    base = (len(RUNS) - 1 - k) * PITCH
    data = load(run)
    if k:                                   # thin rule between generation blocks
        ax.axhline(base + PITCH / 2, color=RULE, lw=0.5, zorder=1)
    for grp, glabel in GROUPS:
        y = base + (HALF if grp == "hard" else -HALF)
        vals = sorted(data[grp])
        off = {-1: [w for w in vals if w < XLO], 1: [w for w in vals if w > XHI]}
        for i, v in enumerate(vals):
            c = ORANGE if v > 5 else BLUE if v < -5 else NEUTRAL
            if v < XLO or v > XHI:          # off-axis: triangle at the edge, value printed beside it; stacked if several
                side = -1 if v < XLO else 1
                j, m = off[side].index(v), len(off[side])
                yy = y + (j - (m - 1) / 2) * 0.32
                ax.scatter(XLO - 0.6 if side < 0 else XHI + 0.6, yy, marker="<" if side < 0 else ">", s=11,
                           color=c, lw=0, zorder=3)
                ax.text((XLO - 2.0) if side < 0 else (XHI + 2.0), yy, f"{v:+.0f}", fontsize=5.6, color=INK2,
                        ha="right" if side < 0 else "left", va="center", zorder=3)
                continue
            jitter = ((i % 3) - 1) * 0.085
            ax.scatter(v, y + jitter, s=8.5, color=c, lw=0, zorder=3, alpha=0.92)
        mu, md = st.mean(vals), st.median(vals)
        ax.plot([md, md], [y - 0.2, y + 0.2], color=INK, lw=1.3, zorder=4, solid_capstyle="butt")
        ax.scatter(mu, y, marker="D", s=14, facecolor="white", edgecolor=INK, lw=0.85, zorder=5)
        # strip label (left, inside the tick-label gutter) and median value (right column)
        ax.text(-0.012, y, glabel, transform=ax.get_yaxis_transform(), fontsize=6.2, color=INK2, ha="right", va="center")
        ax.text(1.012, y, f"{md:+.1f}", transform=ax.get_yaxis_transform(), fontsize=6.4, color=INK,
                ha="left", va="center", weight="bold" if grp == "hard" else "normal")
        stats.append((grp, name, len(vals), mu, md))
    # generation name: bold, centred on the block, left of the strip labels
    ax.text(-0.228, base, name, transform=ax.get_yaxis_transform(), fontsize=7.0, color=INK, weight="bold",
            ha="left", va="center")

ax.text(1.012, (len(RUNS) - 1) * PITCH + HALF + 0.42, "median", transform=ax.get_yaxis_transform(), fontsize=6.0,
        color=INK2, ha="left", va="center")
ax.set_yticks([])
ax.set_ylim(-HALF - 0.42, (len(RUNS) - 1) * PITCH + HALF + 0.42)
ax.set_xlim(XLO - 7, XHI + 7)
ax.set_xticks(range(-30, 41, 10))
ax.tick_params(axis="x", labelsize=6.6, length=2.5, pad=1.8)
for s in ("top", "right", "left"):
    ax.spines[s].set_visible(False)
ax.set_xlabel("Final score, Multi (Same Subagent) minus Single (points)", fontsize=6.8, labelpad=2)

handles = [Line2D([], [], marker="o", ls="", ms=3.0, color=ORANGE, label="Multi ahead (>5)"),
           Line2D([], [], marker="o", ls="", ms=3.0, color=BLUE, label="Single ahead (>5)"),
           Patch(facecolor=BAND, label="$\\pm$5 points"),
           Line2D([], [], marker="D", ls="", ms=3.4, mfc="white", mec=INK, mew=0.85, label="mean"),
           Line2D([], [], color=INK, lw=1.3, label="median")]
ax.legend(handles=handles, loc="lower left", bbox_to_anchor=(-0.005, 1.0), fontsize=6.0, frameon=False, ncol=5,
          handlelength=1.0, handletextpad=0.4, columnspacing=1.0, borderaxespad=0.0, borderpad=0.0)

stem = "fig_gain_by_difficulty_strip_v4_20261109"
for ext in ("pdf", "png"):
    fig.savefig(OUT / f"{stem}.{ext}", dpi=300 if ext == "png" else None)
for s in stats:
    print("%-6s %-12s n=%2d mean %+5.1f median %+5.1f" % s)
