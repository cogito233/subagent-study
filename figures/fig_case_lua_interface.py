#!/usr/bin/env python3
"""fig_case_lua_interface (owner 10-19, "Figure 6 is hard to make sense of"): the lua modularity case of RQ3 redrawn
around the point the 09-29 draft made (fig_case_authorship panel a, sections/06_rq4.tex Finding 6): subagents gain on
leaves that only the core calls and lose on leaves that must call back into a core no agent owned.

One panel, Multi-Extended's final code as a call graph:
  core row          entry -> lexer + parser -> evaluator, written by the main agent alone (943 lines, dark fill);
  loader            base library + loader, which loads each standard library by name (mostly subagent-written);
  nine leaves       one standard library per subagent, box fill = share of lines by main agent / subagents;
                    grey arrows = the loader calls the library (debug: dashed, loaded by name, never written);
                    red arrows = the library must call back into the evaluator (coroutine, debug need its call stack).
  tally under each  tests that only one setup passes in its final snapshot: orange up = only Multi-Extended,
  leaf              blue down = only Single-Extended; the five libraries that only the core calls are one group
                    (+9 / -4, the text's numbers); runtime-error tests (-8) sit beside the evaluator.
Single-Extended appears in the header only (one file, pylua.py, 2,261 lines, score 94.5): the comparison is the tally.

Data: figures/data/case_lua_structure_20261019-1225.json (unchanged; rows_main_sub, tests_only_single_only_multi,
scores), itself from paper/merged-v2-zh/figures/data/case_authorship_0929.json and filecensus_0930.
Palette as the other paper figures: Single #4C78A8, Multi/subagents #F58518, main agent #8C3A0E, cause red #D62728.
Run from the repository root:
    .venv/bin/python paper/venue-issta/scripts/fig_case_lua_interface_20261019_v2.py

v2 (10-19): copy of fig_case_lua_interface_20261019.py (v1) with two box sizes changed, nothing else: the loader box is
wider (its label "base library + loader" overflowed) and the dashed debug box is wider ("never written" was cramped);
the eight other leaf boxes keep their width, the gap between leaves shrinks a little so the row stays centred.
"""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, Rectangle

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "paper/venue-issta/figures"
DATA = OUT / "data/case_lua_structure_20261019-1225.json"
VERSION = "v2"

BLUE, ORANGE, MAINC, RED = "#4C78A8", "#F58518", "#8C3A0E", "#D62728"
INK, INK2, GREY, LIGHT = "#222222", "#555555", "#8A8A8A", "#CFCFCF"
FS = 7
CM = 1 / 2.54
plt.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
                     "font.size": FS, "pdf.fonttype": 42, "axes.unicode_minus": False, "savefig.facecolor": "white"})

LEAVES = ["string", "math", "table", "utf8", "io", "os", "package", "coroutine", "debug"]
INDEP = ["string", "math", "table", "utf8", "io"]


def box(ax, x, y, w, h, main, sub, label, sub_label=None, dashed=False, fs=FS):
    """A module box at (x, y) (lower-left), filled left-to-right by the main-agent / subagent share of its lines."""
    tot = main + sub
    if dashed or tot == 0:
        ax.add_patch(Rectangle((x, y), w, h, fc="white", ec=RED, lw=0.8, ls=(0, (2.5, 1.5)), zorder=3))
        ax.text(x + w / 2, y + h / 2, label, ha="center", va="center", fontsize=fs, color=RED, zorder=4)
        return
    wm = w * main / tot
    if wm > 0:
        ax.add_patch(Rectangle((x, y), wm, h, fc=MAINC, ec="none", zorder=3))
    if w - wm > 0:
        ax.add_patch(Rectangle((x + wm, y), w - wm, h, fc=ORANGE, ec="none", zorder=3))
    ax.add_patch(Rectangle((x, y), w, h, fc="none", ec="white", lw=0.6, zorder=4))
    txt = label if sub_label is None else f"{label}\n{sub_label}"
    ax.text(x + w / 2, y + h / 2, txt, ha="center", va="center", fontsize=fs, color="white", zorder=5,
            linespacing=1.0)


def arrow(ax, p0, p1, color, lw=0.7, ls="-", z=2, ms=5):
    ax.add_patch(FancyArrowPatch(p0, p1, arrowstyle="-|>", mutation_scale=ms, color=color, lw=lw, ls=ls,
                                 shrinkA=0, shrinkB=0, zorder=z))


def draw(d):
    W, H = 13.9, 7.8
    fig = plt.figure(figsize=(W * CM, H * CM))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W)
    ax.set_ylim(0, H)
    ax.set_aspect("equal")
    ax.axis("off")

    M = d["multi"]["rows_main_sub"]
    T = d["tests_only_single_only_multi"]
    s, m = d["single"]["score"], d["multi"]["score"]
    ss, ms = 100 * s[0] / s[1], 100 * m[0] / m[1]
    n_single_lines = sum(d["single"]["files"].values())
    n_multi_lines = sum(sum(v) for v in M.values())
    core = sum(sum(M[k]) for k in ("entry", "lexer + parser", "evaluator"))

    # ---- header: the two runs, scores
    ax.text(0.3, H - 0.3, "Multi-Extended, 2 h:", fontsize=FS + 1, fontweight="bold", color=ORANGE, va="center")
    ax.text(3.5, H - 0.3, f"13 files, {n_multi_lines:,} lines, score {ms:.1f}  (its modules are drawn below)",
            fontsize=FS + 1, color=INK, va="center")
    ax.text(0.3, H - 0.64, "Single-Extended, 4 h:", fontsize=FS + 1, fontweight="bold", color=BLUE, va="center")
    ax.text(3.5, H - 0.64, f"one file, pylua.py, {n_single_lines:,} lines, score {ss:.1f}", fontsize=FS + 1,
            color=INK, va="center")
    ax.text(W - 0.3, H - 0.64, "GPT-5.6 Sol, lua, one run each", fontsize=FS, color=INK2, ha="right", va="center")

    # ---- core row (main agent alone)
    yc, hc = H - 1.95, 0.55
    core_boxes = [("entry", 0.5, 1.45), ("lexer + parser", 2.25, 2.0), ("evaluator", 4.55, 2.0)]
    for name, x, w in core_boxes:
        mn, sb = M[name]
        box(ax, x, yc, w, hc, mn, sb, name, f"{mn + sb} lines")
    arrow(ax, (1.95, yc + hc / 2), (2.25, yc + hc / 2), GREY, lw=0.8)
    arrow(ax, (4.25, yc + hc / 2), (4.55, yc + hc / 2), GREY, lw=0.8)
    ax.add_patch(Rectangle((0.38, yc - 0.12), 6.3, hc + 0.24, fc="none", ec=MAINC, lw=0.6, ls=(0, (1, 1.5)),
                           zorder=1))
    ax.text(0.4, yc + hc + 0.27, f"core: main agent alone, {core} lines; no subagent changed it", fontsize=FS,
            color=MAINC, ha="left", va="center")

    # runtime-error tests beside the evaluator (only Single passes them)
    so_rt, _ = T["runtime-error messages and tracebacks"]
    xr, yr = 7.45, yc + hc / 2
    ax.add_patch(Rectangle((xr - 0.3, yr - 0.1), 0.3, 0.2, fc=BLUE, ec="none", zorder=3))
    ax.text(xr - 0.38, yr, f"−{so_rt}", fontsize=FS, color=BLUE, fontweight="bold", ha="right", va="center")
    ax.text(xr + 0.08, yr + 0.11, "runtime-error messages,", fontsize=FS, color=INK2, ha="left", va="center")
    ax.text(xr + 0.08, yr - 0.11, "tracebacks: need the evaluator's call stack", fontsize=FS, color=INK2, ha="left",
            va="center")

    # ---- loader (right of the evaluator, one row down)
    yl, hl, xl, wl = H - 3.05, 0.5, 6.75, 2.85     # v2: wider loader box (v1: xl 7.1, wl 2.3), shifted left
    mn, sb = M["base library + loader"]
    box(ax, xl, yl, wl, hl, mn, sb, "base library + loader", f"{mn + sb} lines")
    arrow(ax, (6.35, yc), (xl + 0.35, yl + hl), GREY, lw=0.8)
    ax.text(xl + wl + 0.15, yl + hl / 2 + 0.11, "loads each library by name;",
            fontsize=FS, color=INK2, ha="left", va="center")
    ax.text(xl + wl + 0.15, yl + hl / 2 - 0.11, "one subagent wrote each library", fontsize=FS, color=INK2,
            ha="left", va="center")

    # ---- nine leaves: the two that call back into the core at the left, under the evaluator
    order = ["debug", "coroutine", "os", "package"] + INDEP
    yv, hv, wv, gap = H - 4.5, 0.5, 1.22, 0.21        # v2: gap 0.24 -> 0.21, the debug box is wider
    wd = {name: (1.46 if name == "debug" else wv) for name in order}   # v2: dashed debug box 1.46 (v1: 1.22)
    x0 = (W - (sum(wd.values()) + 8 * gap)) / 2
    xs, x = {}, x0
    for name in order:
        xs[name] = x
        x += wd[name] + gap
    for name in order:
        mn, sb = M[name]
        if mn + sb == 0:
            box(ax, xs[name], yv, wd[name], hv, 0, 0, "debug\nnever written", dashed=True, fs=FS - 1)
        else:
            box(ax, xs[name], yv, wd[name], hv, mn, sb, name, f"{mn + sb} lines")
    # loader -> leaf arrows (the core calls the leaf)
    for name in order:
        dashed = name == "debug"
        arrow(ax, (xl + wl / 2, yl), (xs[name] + wd[name] / 2, yv + hv), GREY, lw=0.6,
              ls=(0, (2, 1.5)) if dashed else "-", z=1)
    # leaf -> evaluator arrows (the leaf must call back into the core)
    for name, xe in (("debug", 4.75), ("coroutine", 5.35)):
        arrow(ax, (xs[name] + wd[name] * 0.3, yv + hv), (xe, yc - 0.02), RED, lw=0.9, z=2, ms=6)
    ax.text(0.4, yc - 0.3, "must call back\ninto the evaluator", fontsize=FS, color=RED,
            ha="left", va="top", fontweight="bold", linespacing=1.05)
    ax.text(0.4, yc - 0.78, "(call stack,\nexecution state)", fontsize=FS, color=RED,
            ha="left", va="top", linespacing=1.05)
    ax.text(xs["debug"] + wd["debug"] / 2, yv - 0.12, "none of the 53\nagents wrote it", fontsize=FS - 1,
            color=RED, ha="center", va="top", linespacing=1.0)
    ax.text(xs["coroutine"] + wv / 2 + 0.75, yv - 0.12, "evaluator cannot suspend;\nemulated with threads",
            fontsize=FS - 1, color=RED, ha="center", va="top", linespacing=1.0)

    # ---- tally under the leaves: tests only one setup passes
    yb = H - 5.55                      # baseline
    sc = 1.0 / 49                      # cm per test
    bw = 0.5
    ax.plot([x0 - 0.1, W - x0 + 0.1], [yb, yb], color=INK, lw=0.5, zorder=2)

    def tally(xc, so, mo):
        if mo:
            ax.add_patch(Rectangle((xc - bw / 2, yb), bw, mo * sc, fc=ORANGE, ec="none", zorder=3))
            ax.text(xc, yb + mo * sc + 0.05, f"+{mo}", fontsize=FS, color=ORANGE, fontweight="bold",
                    ha="center", va="bottom")
        if so:
            ax.add_patch(Rectangle((xc - bw / 2, yb - so * sc), bw, so * sc, fc=BLUE, ec="none", zorder=3))
            ax.text(xc, yb - so * sc - 0.05, f"−{so}", fontsize=FS, color=BLUE, fontweight="bold",
                    ha="center", va="top")
        if not so and not mo:
            ax.text(xc, yb - 0.07, "none", fontsize=FS - 1, color=GREY, ha="center", va="top")

    # group: the five libraries only the core calls
    xg0, xg1 = xs["string"], xs["io"] + wv
    xgc = (xg0 + xg1) / 2
    ax.plot([xg0, xg0, xg1, xg1], [yv - 0.1, yv - 0.22, yv - 0.22, yv - 0.1], color=INK2, lw=0.5, zorder=2)
    ax.text(xgc, yv - 0.28, "only the core calls them", fontsize=FS, color=INK2, ha="center", va="top")
    so, mo = T["independent std libraries (string, math, table, utf8, io)"]
    tally(xgc, so, mo)
    for name in ("os", "package"):
        tally(xs[name] + wv / 2, 0, 0)
    so, mo = T["coroutines"]
    tally(xs["coroutine"] + wv / 2, so, mo)
    so, mo = T["debug library"]
    tally(xs["debug"] + wd["debug"] / 2, so, mo)
    so_o, mo_o = T["other"]
    so_t = sum(v[0] for v in T.values())
    mo_t = sum(v[1] for v in T.values())
    ax.text(W - x0 + 0.1, yb - 0.62, f"all tests only one setup passes:\n{so_t} only Single-Extended, "
            f"{mo_t} only Multi-Extended\n({so_o} and {mo_o} of them in no component above)", fontsize=FS - 1,
            color=INK2, ha="right", va="top", linespacing=1.15)

    # ---- key
    ky = 0.58
    kx = x0 - 0.1
    ax.add_patch(Rectangle((kx, ky - 0.1), 0.32, 0.2, fc=MAINC, ec="none"))
    ax.text(kx + 0.4, ky, "main agent", fontsize=FS, va="center")
    kx += 1.75
    ax.add_patch(Rectangle((kx, ky - 0.1), 0.32, 0.2, fc=ORANGE, ec="none"))
    ax.text(kx + 0.4, ky, "subagents  (box fill = share of lines)", fontsize=FS, va="center")
    kx += 4.9
    arrow(ax, (kx, ky), (kx + 0.45, ky), GREY, lw=0.7)
    ax.text(kx + 0.55, ky, "core calls the library", fontsize=FS, va="center")
    kx += 3.0
    arrow(ax, (kx, ky), (kx + 0.45, ky), RED, lw=0.9, ms=6)
    ax.text(kx + 0.55, ky, "calls back into the core", fontsize=FS, va="center", color=RED)
    ky = 0.24
    kx = x0 - 0.1
    ax.add_patch(Rectangle((kx, ky - 0.1), 0.32, 0.2, fc=ORANGE, ec="none"))
    ax.text(kx + 0.4, ky, "tests only Multi-Extended passes (up)", fontsize=FS, va="center")
    kx += 4.6
    ax.add_patch(Rectangle((kx, ky - 0.1), 0.32, 0.2, fc=BLUE, ec="none"))
    ax.text(kx + 0.4, ky, "tests only Single-Extended passes (down), final snapshots", fontsize=FS, va="center")

    OUT.mkdir(parents=True, exist_ok=True)
    base = OUT / f"fig_case_lua_interface_20261019_{VERSION}"
    fig.savefig(str(base) + ".pdf")
    fig.savefig(str(base) + ".png", dpi=300)
    print(json.dumps(dict(out=str(base), single=round(ss, 1), multi=round(ms, 1), core=core,
                          only_single=so_t, only_multi=mo_t)))


if __name__ == "__main__":
    draw(json.loads(DATA.read_text()))
