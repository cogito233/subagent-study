#!/usr/bin/env python3
"""Figure 1 as a layered causal diagram (10-21; v14 of the fig1-dag line; v13 frozen in fig_causal_layered_20261019_v13.py, v12 in fig_causal_layered_20261019.py, v4-v11 in *_v4.py ... *_v11.py).

v16 (11-05): cost label 2.6–3.8× (was 2.6–3.7×); nothing else changed.
v15 (11-03, owner: drop the early-lead claim): no Parallel subagents -> Time edge; RQ1 "we saw" reads "costlier, same end"; cost label 2.6–3.7×.
v14 (10-21): the Parallel subagents -> Time edge label reads "reached sooner" (was "80% reached 5-10 min sooner"); Figure 1 carries no numbers. Nothing else changed.
v13 (owner, 10-19): one added edge Fresh context -> Time, light blue (weak decrease).

Four columns: CAUSE | MEDIATOR | RESULT | WE SAW. Rows RQ1, RQ2, RQ3 top to bottom.
Lines may cross each other but never pass through a box. Edge styles: solid = tested by intervention,
dotted = observed only; grey dashed with a cross = no direct effect. Shade = effect size (dark strong, light weak), blue = decreases.
WE SAW holds four small score-over-time plots, each tied to its factor by a thin dashed leader.
No data; every visible string lives in TEXT.

Usage (repository root):
  .venv/bin/python paper/venue-issta/scripts/fig_causal_layered_20261021_v14.py [--stamp YYYYmmdd-HHMM] [--out DIR]
Output: artifacts/traj/viz/fig1-dag-1019/fig1_causal_layered_<stamp>_v14.{pdf,png}, copied to paper/venue-issta/figures/fig1_causal_layered_v14.{pdf,png}
"""
import argparse
import datetime as dt
import shutil
from pathlib import Path

import matplotlib
matplotlib.use("agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.patches import FancyBboxPatch, Rectangle, Circle, FancyArrowPatch, Ellipse, PathPatch
from matplotlib.path import Path as MPath

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "artifacts/traj/viz/fig1-dag-1019"
FIG = Path(__file__).resolve().parents[1] / "figures"

BLUE, ORANGE, INK, INK2 = "#4C78A8", "#F58518", "#222222", "#555555"
GREY, LGREY, DARK, PALE = "#9A9A9A", "#D9D9D9", "#333333", "#F9D3A8"
FS = 7.0
plt.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
                     "font.size": FS, "pdf.fonttype": 42, "ps.fonttype": 42})

TEXT = {
    "cols": ["CAUSE", "MEDIATOR", "RESULT", "WE SAW"],
    "parallel": "Parallel\nsubagents", "probe": "Probe\nprompt", "sessions": "New\nsessions",
    "ability": "Model\ngeneration", "ability_sub": "long-horizon ability", "ability_tag": "RQ2 compares",
    "task": "Task\nstructure", "task_tag": "RQ3 observes",
    "check": "Self-checking", "fresh": "Fresh\ncontext", "modular": "Modularity",
    "cost": "Cost", "time": "Time", "score": "Score",
    "plus": "+", "plus3": "+++", "minus": "−",
    "saw": ["costlier, same end", "higher, stops later", "jump after a plateau", "keeps growing"],
    "saw_rq": ["RQ1", "RQ2", "RQ3", "RQ3"],
    "legend_with": "with", "legend_without": "without",
    "cost_lbl": "2.6\u20133.8\u00d7", "time_lbl": "reached sooner", "bus_lbl": "hard tasks",
    "legend_inc": "increases (dark = strong, light = weak)", "legend_blue": "decreases",
    "legend_obs": "observed, not tested", "legend_nodirect": "no direct effect",
}

# ------------------------------------------------------------------ geometry (cm)
W, H = 13.9, 6.45
CX = {"cause": 1.3, "med": 5.3, "res": 9.5, "saw": 12.375}                          # column centres
RY = {"par": 5.45, "probe": 4.5, "abil": 3.5, "sess": 2.5, "task": 1.5}          # CAUSE rows
RY.update({"chk": (RY["probe"] + RY["abil"]) / 2, "fresh": RY["sess"], "mod": RY["task"],
           "cost": 5.45, "time": 4.5, "score": 3.05})
NW, NH, MW = 1.9, 0.6, 2.1
DASH, DOT = (0, (3, 2)), (0, (1, 1.6))


def node(ax, x, y, label, kind, w=NW, h=NH, glyph=None, sub=None):
    style = {"set": dict(fc=DARK, ec=DARK, tc="white", ls="-"),
             "given": dict(fc="#EFEFEF", ec=LGREY, tc=INK2, ls="-"),
             "latent": dict(fc="#F5F5F5", ec=GREY, tc=INK2, ls=DASH),
             "mid": dict(fc="white", ec=ORANGE, tc=INK, ls="-"),
             "res": dict(fc="white", ec=BLUE, tc=INK, ls="-")}[kind]
    ax.add_patch(FancyBboxPatch((x - w / 2, y - h / 2), w, h, boxstyle="round,pad=0,rounding_size=0.1",
                                fc=style["fc"], ec=style["ec"], lw=0.9, ls=style["ls"], zorder=3))
    tx = x + (0.2 if glyph else 0.0)
    ty = y + (0.09 if sub else 0.0)
    ax.text(tx, ty, label, ha="center", va="center", color=style["tc"], fontsize=FS, zorder=4, linespacing=1.0)
    if sub:
        ax.text(tx, y - h / 2 + 0.08, sub, ha="center", va="bottom", color=GREY, fontsize=4.6, zorder=4)
    if glyph:
        glyph(ax, x - w / 2 + 0.36, y, style["tc"] if kind == "set" else INK2)
    return dict(l=x - w / 2, r=x + w / 2, t=y + h / 2, b=y - h / 2, x=x, y=y)


def tag(ax, x, y, s, outline=False, color=None):
    color = color or INK2
    ax.text(x, y, s, ha="left", va="center", fontsize=5.3, color=color, zorder=6,
            bbox=dict(boxstyle="round,pad=0.18,rounding_size=0.25", fc="white", ec=color if outline else "none", lw=0.5))


POS, WEAK, NEG, NODIR = "#333333", "#A0A0A0", "#4C78A8", "#888888"   # shade = strength, hue = sign
WEAKNEG = "#A5BBD3"                                                 # NEG blended 50% with white: weak decrease
LW = 1.1                                                            # all causal edges share one width


def arrow(ax, p, q, color=POS, ls="-", lw=LW, head=True, z=2):
    ax.add_patch(FancyArrowPatch(p, q, arrowstyle="-|>,head_length=3.0,head_width=1.9" if head else "-",
                                 color=color, lw=lw, ls=ls, shrinkA=0, shrinkB=0, zorder=z, mutation_scale=1))


def sign(ax, x, y, s):
    ax.text(x, y, s, ha="center", va="center", fontsize=6, color=INK, zorder=6, fontweight="bold",
            bbox=dict(boxstyle="round,pad=0.1", fc="white", ec="none"))


# ------------------------------------------------------------------ glyphs (about 0.4 cm, centred at x, y)
def g_fanout(ax, x, y, c):
    ax.add_patch(Rectangle((x - 0.22, y - 0.07), 0.13, 0.14, fc="none", ec=c, lw=0.6, zorder=5))
    for dy in (-0.17, 0.0, 0.17):
        ax.plot([x - 0.09, x + 0.07], [y, y + dy], color=c, lw=0.5, zorder=5)
        ax.add_patch(Rectangle((x + 0.07, y + dy - 0.05), 0.11, 0.10, fc="none", ec=c, lw=0.6, zorder=5))


def g_magnifier(ax, x, y, c):
    ax.add_patch(Circle((x - 0.04, y + 0.04), 0.12, fc="none", ec=c, lw=0.7, zorder=5))
    ax.plot([x + 0.05, x + 0.17], [y - 0.05, y - 0.17], color=c, lw=1.1, zorder=5, solid_capstyle="round")
    ax.plot([x - 0.10, x - 0.06, x + 0.02], [y + 0.04, y - 0.01, y + 0.10], color=c, lw=0.6, zorder=5)


def g_bubble(ax, x, y, c):
    ax.add_patch(FancyBboxPatch((x - 0.18, y - 0.08), 0.36, 0.24, boxstyle="round,pad=0,rounding_size=0.06",
                                fc="white", ec=c, lw=0.6, zorder=5))
    ax.plot([x - 0.10, x - 0.14, x - 0.04], [y - 0.08, y - 0.19, y - 0.08], color=c, lw=0.6, zorder=6)
    ax.plot([x - 0.10, x + 0.10], [y + 0.04, y + 0.04], color=c, lw=0.5, ls=(0, (1, 1.2)), zorder=6)


def g_blocks(ax, x, y, c):
    ax.add_patch(Rectangle((x - 0.22, y - 0.14), 0.18, 0.28, fc=LGREY, ec=c, lw=0.5, zorder=5))
    for i in range(2):
        for j in range(2):
            ax.add_patch(Rectangle((x + 0.02 + i * 0.11, y - 0.14 + j * 0.15), 0.09, 0.12, fc="white", ec=c, lw=0.5, zorder=5))


def g_coins(ax, x, y, c):
    for k in range(3):
        ax.add_patch(Ellipse((x, y - 0.12 + k * 0.1), 0.34, 0.12, fc="white", ec=c, lw=0.6, zorder=5 + k))


def g_clock(ax, x, y, c):
    ax.add_patch(Circle((x, y), 0.15, fc="white", ec=c, lw=0.7, zorder=5))
    ax.plot([x, x], [y, y + 0.1], color=c, lw=0.7, zorder=6)
    ax.plot([x, x + 0.08], [y, y], color=c, lw=0.7, zorder=6)


def g_curve(ax, x, y, c):
    t = np.linspace(0, 1, 30)
    ax.plot(x - 0.18 + 0.36 * t, y - 0.12 + 0.26 * (1 - np.exp(-3.5 * t)), color=c, lw=0.8, zorder=5)
    ax.plot([x - 0.18, x - 0.18, x + 0.18], [y + 0.14, y - 0.14, y - 0.14], color=c, lw=0.5, zorder=5)


def g_prompt(ax, x, y, c):
    ax.plot([x - 0.18, x - 0.08, x - 0.18], [y + 0.1, y, y - 0.1], color=c, lw=0.7, zorder=5)
    ax.plot([x - 0.02, x + 0.18], [y - 0.1, y - 0.1], color=c, lw=0.7, zorder=5)


def g_sessions(ax, x, y, c):
    for k in range(2):
        ax.add_patch(Rectangle((x - 0.18 + k * 0.12, y - 0.12 + k * 0.08), 0.24, 0.2, fc=DARK, ec=c, lw=0.6, zorder=5 + k))
    ax.plot([x + 0.08, x + 0.18], [y + 0.08, y + 0.08], color=c, lw=0.7, zorder=8)
    ax.plot([x + 0.13, x + 0.13], [y + 0.03, y + 0.13], color=c, lw=0.7, zorder=8)


def g_graph(ax, x, y, c):
    pts = [(x - 0.16, y + 0.1), (x + 0.02, y + 0.12), (x + 0.16, y - 0.02), (x - 0.1, y - 0.12), (x + 0.06, y - 0.13)]
    for a, b in ((0, 1), (1, 2), (0, 3), (3, 4), (1, 4)):
        ax.plot([pts[a][0], pts[b][0]], [pts[a][1], pts[b][1]], color=c, lw=0.5, zorder=5)
    for q in pts:
        ax.add_patch(Circle(q, 0.035, fc=c, ec="none", zorder=6))


def g_eye(ax, x, y, c, r=0.13):
    """Almond outline with a pupil, on a white backing, for 'observed, not tested'."""
    ax.add_patch(Circle((x, y), r + 0.05, fc="white", ec="none", zorder=5))
    path = MPath([(x - r, y), (x, y + 0.95 * r), (x + r, y), (x, y - 0.95 * r), (x - r, y)],
                 [MPath.MOVETO, MPath.CURVE3, MPath.CURVE3, MPath.CURVE3, MPath.CURVE3])
    ax.add_patch(PathPatch(path, fc="white", ec=c, lw=0.6, zorder=6))
    ax.add_patch(Circle((x, y), 0.3 * r, fc=c, ec="none", zorder=7))


def g_rising(ax, x, y, c):
    for k, hgt in enumerate((0.08, 0.16, 0.26)):
        ax.add_patch(Rectangle((x - 0.17 + k * 0.12, y - 0.13), 0.09, hgt, fc="white", ec=c, lw=0.6, zorder=5))


# ------------------------------------------------------------------ WE SAW plots
def curves(kind):
    t = np.linspace(0, 1, 60)
    if kind == 0:
        return t, 0.9 * (1 - np.exp(-4 * t)), 0.9 * (1 - np.exp(-4 * t)) - 0.03   # v15: no early lead; same end
    if kind == 1:
        return t, 0.95 * (1 - np.exp(-4 * t)), np.where(t < 0.45, 0.7 * (1 - np.exp(-6 * t)), np.nan)
    if kind == 2:
        b = 0.55 * (1 - np.exp(-6 * t))
        return t, b + np.where(t > 0.5, 0.35 * (1 - np.exp(-8 * (t - 0.5))), 0), b
    return t, 0.35 + 0.6 * t, 0.55 * (1 - np.exp(-6 * t))


def saw_plot(ax, x, y, kind, title, rq, w=2.65, h=0.62):
    """Small score-over-time plot centred at (x, y); orange = with, grey = without; title above."""
    x0, y0 = x - w / 2, y - h / 2
    ax.plot([x0, x0, x0 + w], [y0 + h, y0, y0], color=GREY, lw=0.5, zorder=3)
    t, a, b = curves(kind)
    ax.plot(x0 + w * t, y0 + 0.04 + h * 0.82 * b, color=GREY, lw=0.9, zorder=4)
    ax.plot(x0 + w * t, y0 + 0.04 + h * 0.82 * a, color=ORANGE, lw=0.9, zorder=5)
    ax.text(x0, y0 + h + 0.09, title, ha="left", va="bottom", fontsize=5.8, color=INK)
    return dict(l=x0, r=x0 + w, t=y0 + h, b=y0, x=x, y=y)


def leader(ax, pts):
    """Pale solid line tying a WE SAW plot to its factor (not an edge: no arrowhead, no dash)."""
    xs, ys = zip(*pts)
    ax.plot(xs, ys, color=PALE, lw=0.7, ls="-", zorder=1, solid_capstyle="round")


def sign_on(ax, p, q, frac, s):
    """Sign placed on the edge itself, frac of the way from the source."""
    sign(ax, p[0] + frac * (q[0] - p[0]), p[1] + frac * (q[1] - p[1]), s)


# ------------------------------------------------------------------ figure
def draw(ax):
    ax.set_xlim(0, W); ax.set_ylim(0, H); ax.set_aspect("equal"); ax.axis("off")
    for key, s in zip(("cause", "med", "res", "saw"), TEXT["cols"]):
        ax.text(CX[key], H - 0.2, s, ha="center", va="center", fontsize=6, color=GREY, fontweight="bold")

    # ---- CAUSE
    par = node(ax, CX["cause"], RY["par"], TEXT["parallel"], "set", glyph=g_fanout)
    probe = node(ax, CX["cause"], RY["probe"], TEXT["probe"], "set", glyph=g_prompt)
    abil = node(ax, CX["cause"], RY["abil"], TEXT["ability"], "latent", h=0.76, sub=TEXT["ability_sub"])
    sess = node(ax, CX["cause"], RY["sess"], TEXT["sessions"], "set", glyph=g_sessions)
    task = node(ax, CX["cause"], RY["task"], TEXT["task"], "given", glyph=g_graph)
    for n, s in ((par, "RQ1"), (probe, "RQ2"), (sess, "RQ3")):
        tag(ax, n["l"] + 0.05, n["t"] + 0.1, s)
    tag(ax, abil["l"] + 0.05, abil["t"] + 0.1, TEXT["ability_tag"], outline=True)
    tag(ax, task["l"] + 0.05, task["t"] + 0.1, TEXT["task_tag"], outline=True)

    # ---- MEDIATOR
    chk = node(ax, CX["med"], RY["chk"], TEXT["check"], "mid", w=MW, glyph=g_magnifier)
    fre = node(ax, CX["med"], RY["fresh"], TEXT["fresh"], "mid", w=MW, glyph=g_bubble)
    mod = node(ax, CX["med"], RY["mod"], TEXT["modular"], "mid", w=MW, glyph=g_blocks)

    # ---- RESULT
    cost = node(ax, CX["res"], RY["cost"], TEXT["cost"], "res", glyph=g_coins)
    time = node(ax, CX["res"], RY["time"], TEXT["time"], "res", glyph=g_clock)
    score = node(ax, CX["res"], RY["score"], TEXT["score"], "res", glyph=g_curve)

    # ---- mediator group box, one bus arrow from parallel subagents
    pad = 0.18
    gl, gr, gt, gb = chk["l"] - pad, chk["r"] + pad, chk["t"] + pad, mod["b"] - pad
    ax.add_patch(FancyBboxPatch((gl, gb), gr - gl, gt - gb, boxstyle="round,pad=0,rounding_size=0.15",
                                fc="#FFF9F2", ec=ORANGE, lw=0.6, ls=(0, (2, 1.5)), zorder=0))
    # ---- edges: parallel subagents
    pc, qc = (par["r"], par["y"] + 0.12), (cost["l"], cost["y"] + 0.14)
    pt, qt = (par["r"], par["y"] - 0.02), (time["l"], time["y"] + 0.1)
    arrow(ax, pc, qc)
    arrow(ax, (par["r"], par["y"] - 0.16), (gl + 0.4, gt))
    f = 0.33; ax.text(pc[0] + f * (qc[0] - pc[0]), pc[1] + f * (qc[1] - pc[1]) + 0.08, TEXT["cost_lbl"],
                      ha="center", va="bottom", fontsize=5.3, color=POS, zorder=6)
    b0, b1 = (par["r"], par["y"] - 0.16), (gl + 0.4, gt)
    ang = np.degrees(np.arctan2(b1[1] - b0[1], b1[0] - b0[0]))
    f = 0.42
    ax.text(b0[0] + f * (b1[0] - b0[0]), b0[1] + f * (b1[1] - b0[1]), TEXT["bus_lbl"], ha="center", va="center",
            fontsize=5.3, color=INK2, style="italic", rotation=ang, rotation_mode="anchor", zorder=6,
            bbox=dict(boxstyle="round,pad=0.1", fc="white", ec="none"))
    # no direct effect on score: faint dashed curve over the group box, with a cross
    P = [(par["x"], par["b"]), (2.9, 4.5), (7.0, 5.5), (score["l"], score["y"] + 0.15)]
    ax.add_patch(PathPatch(MPath(P, [MPath.MOVETO, MPath.CURVE4, MPath.CURVE4, MPath.CURVE4]), fc="none", ec=NODIR,
                           lw=0.8, ls=(0, (2, 2)), zorder=1))
    bt = 0.47
    bz = lambda i: ((1 - bt) ** 3 * P[0][i] + 3 * (1 - bt) ** 2 * bt * P[1][i] + 3 * (1 - bt) * bt ** 2 * P[2][i] + bt ** 3 * P[3][i])
    ax.text(bz(0), bz(1), "\u00d7", ha="center", va="center", fontsize=8, color=INK2, zorder=6,
            bbox=dict(boxstyle="circle,pad=0.05", fc="white", ec="none"))
    # ---- edges: other causes -> mediators
    arrow(ax, (probe["r"], probe["y"]), (chk["l"], chk["y"] + 0.1))
    arrow(ax, (abil["r"], abil["y"]), (chk["l"], chk["y"] - 0.14))
    arrow(ax, (sess["r"], sess["y"]), (fre["l"], fre["y"]))
    arrow(ax, (task["r"], task["y"]), (mod["l"], mod["y"]))
    # ---- edges: mediators -> results
    arrow(ax, (chk["r"], chk["y"] - 0.1), (score["l"], score["y"] + 0.14))
    arrow(ax, (chk["r"], chk["y"] + 0.2), (cost["l"], cost["y"] - 0.14), color=WEAK)
    arrow(ax, (chk["r"], chk["y"] + 0.06), (time["l"], time["y"] - 0.12), color=WEAK)
    arrow(ax, (fre["r"], fre["y"]), (score["l"], score["y"]))
    arrow(ax, (fre["r"], fre["y"] + 0.16), (cost["l"] + 0.06, cost["b"]), color=WEAK)
    arrow(ax, (fre["r"], fre["y"] + 0.08), (time["l"] + 0.3, time["b"]), color=WEAKNEG)   # v13: fresh context slightly reduces time
    pm, qm = (mod["r"], mod["y"]), (score["l"], score["y"] - 0.14)
    arrow(ax, pm, qm, color=GREY, ls=DOT, lw=0.9, head=False)
    g_eye(ax, (pm[0] + qm[0]) / 2, (pm[1] + qm[1]) / 2, INK2)
    # v17 (owner 11-09): modularity both helps and breaks code (RQ3 scope)
    f = 0.66; ax.text(pm[0] + f * (qm[0] - pm[0]) + 0.12, pm[1] + f * (qm[1] - pm[1]) - 0.08, "helps / breaks",
                      ha="left", va="top", fontsize=5.3, color=INK2, style="italic", zorder=6,
                      bbox=dict(boxstyle="round,pad=0.1", fc="white", ec="none"))

    # ---- WE SAW
    rows = (RY["par"], RY["chk"], RY["fresh"], RY["mod"])
    plots = [saw_plot(ax, CX["saw"], y, k, TEXT["saw"][k], TEXT["saw_rq"][k]) for k, y in enumerate(rows)]
    ytop = H - 0.45
    leader(ax, [(plots[0]["l"], plots[0]["y"]), (cost["r"] + 0.35, plots[0]["y"]), (cost["r"] + 0.35, ytop),
                (par["x"], ytop), (par["x"], par["t"])])
    leader(ax, [(plots[1]["l"], plots[1]["y"]), (chk["r"], chk["y"] - 0.2)])
    leader(ax, [(plots[2]["l"], plots[2]["y"]), (fre["r"], fre["y"] - 0.1)])
    leader(ax, [(plots[3]["l"], plots[3]["y"]), (mod["r"], mod["y"])])

    # ---- legend, one row directly under the figure, spread evenly over the full width
    ly, fs, cw = 0.45, 6.0, 0.104          # cw: average glyph width (cm) at fs
    items = [
        (lambda x0: (ax.plot([x0, x0 + 0.2], [ly, ly], color=POS, lw=LW),
                     ax.plot([x0 + 0.24, x0 + 0.44], [ly, ly], color=WEAK, lw=LW)), TEXT["legend_inc"]),
        (lambda x0: ax.plot([x0, x0 + 0.4], [ly, ly], color=NEG, lw=LW), TEXT["legend_blue"]),
        (lambda x0: (ax.plot([x0, x0 + 0.44], [ly, ly], color=GREY, lw=0.9, ls=DOT), g_eye(ax, x0 + 0.22, ly, INK2, r=0.1)),
         TEXT["legend_obs"]),
        (lambda x0: (ax.plot([x0, x0 + 0.4], [ly, ly], color=NODIR, lw=0.8, ls=(0, (2, 2))),
                     ax.text(x0 + 0.2, ly, "\u00d7", ha="center", va="center", fontsize=7, color=INK2)), TEXT["legend_nodirect"]),
        (lambda x0: (ax.plot([x0, x0 + 0.3], [ly, ly], color=ORANGE, lw=0.9),
                     ax.text(x0 + 0.36, ly, TEXT["legend_with"], ha="left", va="center", fontsize=fs, color=INK2),
                     ax.plot([x0 + 0.95, x0 + 1.25], [ly, ly], color=GREY, lw=0.9)), TEXT["legend_without"]),
    ]
    def text_w(lbl):   # measured width in data units (cm)
        t = ax.text(0, 0, lbl, fontsize=fs); rend = ax.figure.canvas.get_renderer()
        w = t.get_window_extent(rend).transformed(ax.transData.inverted()).width; t.remove(); return w
    tw = [text_w(lbl) for _, lbl in items]
    widths = [0.52 + w for w in tw[:-1]] + [1.31 + tw[-1]]
    x0, x1 = par["l"] - 0.05, CX["saw"] + 2.65 / 2
    gap = (x1 - x0 - sum(widths)) / (len(items) - 1)
    x = x0
    for (draw_sample, lbl), wd, w in zip(items, widths, tw):
        draw_sample(x)
        ax.text(x + (wd - w), ly, lbl, ha="left", va="center", fontsize=fs, color=INK2)
        x += wd + gap


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stamp", default=dt.datetime.now().strftime("%Y%m%d-%H%M"))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--version", default="v17")
    a = ap.parse_args()
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    fig = plt.figure(figsize=(W / 2.54, H / 2.54))
    ax = fig.add_axes([0, 0, 1, 1])
    draw(ax)
    # crop the data window to the ink (0.08 cm margin) and keep the width at exactly W cm
    fig.canvas.draw()
    from matplotlib.transforms import Bbox
    rend = fig.canvas.get_renderer()
    skip = {ax.patch, ax.xaxis, ax.yaxis, *ax.spines.values()}
    boxes = [c.get_window_extent(rend) for c in ax.get_children() if c not in skip and hasattr(c, "get_window_extent")]
    bb = Bbox.union([b for b in boxes if b.width > 0 and b.height > 0]).transformed(ax.transData.inverted())
    m = 0.08
    xl, xr, yb, yt = bb.x0 - m, bb.x1 + m, bb.y0 - m, bb.y1 + m
    ax.set_xlim(xl, xr); ax.set_ylim(yb, yt)
    fig.set_size_inches(W / 2.54, W / 2.54 * (yt - yb) / (xr - xl))
    print(f"ink window x {xl:.2f}..{xr:.2f} y {yb:.2f}..{yt:.2f} -> {W:.1f} x {W * (yt - yb) / (xr - xl):.2f} cm")
    base = out / f"fig1_causal_layered_{a.stamp}_{a.version}"
    for ext in ("png", "pdf"):
        p = base.with_suffix("." + ext)
        if p.exists():
            raise SystemExit(f"refusing to overwrite {p}")
        fig.savefig(p, dpi=300 if ext == "png" else None)
        print(p)
        fixed = FIG / f"fig1_causal_layered_{a.version}.{ext}"
        shutil.copyfile(p, fixed)
        print(fixed)


if __name__ == "__main__":
    main()
