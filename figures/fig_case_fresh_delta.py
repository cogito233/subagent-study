#!/usr/bin/env python3
"""Case figure (2026-10-25 v1): GPT-6.1 Sol delta, first 1.5 h after the switch at Single-Extended's 8.2 h plateau.
Top: one lane per session (continued session, fresh sessions 1 and 2 of the two chains); each tick is one comparison
(a command that runs both the reference program and the agent's program; detector v6), dark and tall if it targets
language syntax highlighting (target.is_syntax on the command text), light and short otherwise; small marks under the
lane are edits. Bottom: hidden tests gained over the plateau code (776 of 949), best so far, per 10-min snapshot.
Data: artifacts/analysis/case_fresh_delta_20261025/timeline_20261025_v1.json (see docs/CASE_FRESH_CONTEXT_DELTA_20261025_v1.md).
Run from the repository root: .venv/bin/python paper/venue-issta/scripts/fig_case_fresh_delta_20261025_v1.py"""
import json
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "artifacts/analysis/case_fresh_delta_20261025/timeline_20261025_v1.json"
OUT = ROOT / "paper/venue-issta/figures/fig_case_fresh_delta_20261025_v1"
FS = 7.5
INK, INK2, GRID = "#1f1f1f", "#555555", "#d9d9d9"
SYN, OTHER, EDIT = "#b5452b", "#7fa7d6", "#444444"   # syntax ticks dark red-brown; other features light blue
LINES = {"same": dict(color="#1f1f1f", ls="-", lw=1.6), "fresh1": dict(color="#2f6db3", ls="--", lw=1.4),
         "fresh2": dict(color="#2f6db3", ls="-", lw=1.4)}
NAMES = {"same": "Continued session", "fresh1": "Fresh session, chain 1", "fresh2": "Fresh session, chain 2"}
plt.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
                     "font.size": FS, "axes.labelsize": FS, "xtick.labelsize": FS, "ytick.labelsize": FS,
                     "axes.spines.top": False, "axes.spines.right": False, "axes.linewidth": 0.6, "pdf.fonttype": 42,
                     "xtick.major.width": 0.6, "ytick.major.width": 0.6, "savefig.facecolor": "white"})


def main():
    d = json.load(open(DATA))
    S = d["sessions"]
    order = ["same", "fresh1", "fresh2"]
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(5.5, 3.0), sharex=True, gridspec_kw=dict(height_ratios=[1.15, 1], hspace=0.12))
    for i, n in enumerate(order):
        y = 2 - i
        c = S[n]["comparisons"]
        oth = [x["min"] for x in c if not x["syntax"]]
        syn = [x["min"] for x in c if x["syntax"]]
        a1.vlines(oth, y - 0.18, y + 0.18, color=OTHER, lw=0.9)
        a1.vlines(syn, y - 0.30, y + 0.30, color=SYN, lw=1.1)
        a1.plot(S[n]["edits"], [y - 0.42] * len(S[n]["edits"]), ls="none", marker="|", ms=3, mew=0.7, color=EDIT)
        ns, nt = len(syn), len(c)
        a1.text(91.5, y, f"{ns} of {nt}\nsyntax", fontsize=FS - 0.5, color=INK2, va="center", ha="left", linespacing=1.0)
    a1.set_yticks([2, 1, 0], [NAMES[n] for n in order])
    a1.tick_params(axis="y", length=0)
    a1.spines["left"].set_visible(False)
    a1.set_ylim(-0.6, 2.45)
    leg = [Line2D([0], [0], color=SYN, lw=1.3, label="comparison: language syntax highlighting"),
           Line2D([0], [0], color=OTHER, lw=1.3, label="comparison: other features"),
           Line2D([0], [0], color=EDIT, ls="none", marker="|", ms=4, mew=0.8, label="edit")]
    a1.legend(handles=leg, loc="lower left", bbox_to_anchor=(0.0, 1.0), ncol=3, frameon=False, fontsize=FS - 0.5,
              handlelength=1.2, columnspacing=1.2, borderaxespad=0.1)

    for n in order:
        pts = [(0.0, 0)]
        best = 0
        for s in S[n]["snapshots"]:
            best = max(best, s["passed"] - d["seed_tests"])
            pts.append((s["min"], best))
        xs, ys = zip(*pts)
        a2.step(xs, ys, where="post", **LINES[n])
        a2.text(91.5, ys[-1], f"+{ys[-1]}", fontsize=FS - 0.5, color=LINES[n]["color"], va="center", ha="left")
    a2.set_ylabel("Hidden tests gained\nover plateau code", linespacing=1.05)
    a2.set_ylim(-3, 60)
    a2.set_yticks([0, 20, 40])
    a2.grid(axis="y", color=GRID, lw=0.5)
    a2.set_xlim(0, 90)
    a2.set_xticks(range(0, 91, 15))
    a2.set_xlabel("Agent minutes after the switch (Single-Extended plateau, 8.2 h)")
    hl = [Line2D([0], [0], label=NAMES[n], **LINES[n]) for n in order]
    a2.legend(handles=hl, loc="upper left", frameon=False, fontsize=FS - 0.5, handlelength=2.2, borderaxespad=0.2)
    fig.subplots_adjust(left=0.235, right=0.9, top=0.9, bottom=0.14)
    fig.savefig(str(OUT) + ".pdf")
    fig.savefig(str(OUT) + ".png", dpi=200)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
