#!/usr/bin/env python3
"""fig_case_deps_delta (v1, 2026-10-25): appendix case study, dependency structure on delta.
Three layered dependency graphs (users above what they use), GPT-6.1 Sol snapshots of tab:structure_long plus the
upstream Rust program:
  Single-Extended  nodes = call-graph communities of the unit graph (the program is 89% one file)
  Multi-Extended   nodes = files
  Upstream (Rust)  nodes = files (= Rust modules, 09-26 census graph)
Node area is proportional to lines (lizard NLOC; for communities, unit lines scaled to the program's NLOC). Mutually
dependent nodes (a strongly connected component, SCC) are boxed and drawn as one block: edges are drawn between blocks
only (the condensation), so inside a box every member reaches every other. Layer = longest dependency chain below a
block (census longest_path convention). The hub (file depended on by the most other files) has a dark ring.
Data: artifacts/analysis/case_deps_delta_20261025/deps_delta.json (deps_analysis.py) and
      artifacts/analysis/case_structure_delta_20261025/perfile_delta.jsonl.
Run from the repository root:  .venv/bin/python paper/venue-issta/scripts/fig_case_deps_delta_20261025_v1.py
"""
import collections
import json
import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Circle, FancyBboxPatch

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "artifacts/analysis/case_deps_delta_20261025/deps_delta.json"
OUT = ROOT / "paper/venue-issta/figures"
STEM = "fig_case_deps_delta_20261025_v1"

BLUE, ORANGE, GREY = "#4C78A8", "#F58518", "#A8A8A8"
INK, INK2, EDGE, BOX = "#222222", "#555555", "#B5B5B5", "#E9E9E9"
FS = 7
plt.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
                     "font.size": FS, "pdf.fonttype": 42, "savefig.facecolor": "white"})
K = 0.0042          # node diameter (in) = K * sqrt(NLOC); same scale in every panel


def sccs(nodes, edges):
    adj = collections.defaultdict(list)
    for a, b in edges:
        adj[a].append(b)
    idx, low, st, on, out, c = {}, {}, [], set(), [], [0]

    def f(v):
        idx[v] = low[v] = c[0]; c[0] += 1; st.append(v); on.add(v)
        for x in sorted(adj[v]):
            if x not in idx:
                f(x); low[v] = min(low[v], low[x])
            elif x in on:
                low[v] = min(low[v], idx[x])
        if low[v] == idx[v]:
            comp = []
            while True:
                x = st.pop(); on.discard(x); comp.append(x)
                if x == v:
                    break
            out.append(comp)
    for v in sorted(nodes):
        if v not in idx:
            f(v)
    return out


def layout(nodes, edges, size, width):
    """-> blocks [(members, layer)], node positions, block rects, condensed edges; inches, top layer at y=0."""
    comps = sccs(nodes, edges)
    cof = {m: i for i, cm in enumerate(comps) for m in cm}
    ce = {(cof[a], cof[b]) for a, b in edges if cof[a] != cof[b]}
    succ = collections.defaultdict(set)
    for a, b in ce:
        succ[a].add(b)
    depth = {}

    def d(i):
        if i not in depth:
            depth[i] = 1 + max((d(j) for j in succ[i]), default=0)
        return depth[i]
    for i in range(len(comps)):
        d(i)
    L = max(depth.values())
    rows = collections.defaultdict(list)
    for i in range(len(comps)):
        rows[depth[i]].append(i)
    gap = 0.035
    # block extents: singleton = node; SCC = grid of members inside a box
    ext = {}
    inner = {}
    for i, cm in enumerate(comps):
        ds = {m: K * math.sqrt(size[m]) for m in cm}
        if len(cm) == 1:
            ext[i] = (ds[cm[0]], ds[cm[0]]); inner[i] = {cm[0]: (ds[cm[0]] / 2, ds[cm[0]] / 2)}
            continue
        mem = sorted(cm, key=lambda m: -size[m])
        maxw = width - 0.1
        # shelf packing in rows of width <= maxw
        pos, x, y, rowh, w = {}, 0.03, 0.03, 0, 0
        for m in mem:
            if x + ds[m] > maxw and x > 0.03:
                y += rowh + 0.02; x, rowh = 0.03, 0
            pos[m] = (x + ds[m] / 2, y + ds[m] / 2); x += ds[m] + 0.02; rowh = max(rowh, ds[m]); w = max(w, x)
        ext[i] = (w + 0.01, y + rowh + 0.03); inner[i] = pos
    # order rows: barycentre of users above (top-down)
    xc = {}
    P, R = {}, {}
    y = 0.0
    for lay in range(L, 0, -1):
        row = rows[lay]
        if lay < L:
            def bc(i):
                us = [xc[a] for a, b in ce if b == i and a in xc]
                return sum(us) / len(us) if us else width / 2
            row.sort(key=bc)
        else:
            row.sort(key=lambda i: -sum(size[m] for m in comps[i]))
        tw = sum(ext[i][0] for i in row) + gap * (len(row) - 1)
        if tw > width:     # wrap a wide row into two staggered sub-rows
            half = len(row) // 2 + len(row) % 2
            subrows = [row[0::2], row[1::2]]
        else:
            subrows = [row]
        for sr in subrows:
            tw = sum(ext[i][0] for i in sr) + gap * (len(sr) - 1)
            x = (width - tw) / 2
            h = max(ext[i][1] for i in sr)
            for i in sr:
                w_, h_ = ext[i]
                bx, by = x, y + (h - h_) / 2
                R[i] = (bx, by, w_, h_)
                for m, (px, py) in inner[i].items():
                    P[m] = (bx + px, by + py)
                xc[i] = bx + w_ / 2
                x += w_ + gap
            y += h + 0.07
        y += 0.03
    return comps, P, R, ce, y


def panel(fig, x0, y0top, width, title, sub, foot, lay, nodes, size, color, hub=None, hub_label=None, hub_dy=0.0,
          foot_y=None, hub_dx=0.0):
    comps, P, R, ce, H = lay
    FIGH = fig.get_figheight()
    ax = fig.add_axes([x0 / fig.get_figwidth(), (y0top - H) / FIGH, width / fig.get_figwidth(), H / FIGH])
    ax.set_xlim(0, width); ax.set_ylim(H, 0); ax.axis("off")
    for a, b in ce:   # condensed edges: from the bottom of the user block to the top of the used block
        ax0, ay0, aw, ah = R[a]; bx0, by0, bw, bh = R[b]
        ax.plot([ax0 + aw / 2, bx0 + bw / 2], [ay0 + ah, by0], color=EDGE, lw=0.35, zorder=1, solid_capstyle="round")
    for i, cm in enumerate(comps):
        if len(cm) > 1:
            bx, by, bw, bh = R[i]
            ax.add_patch(FancyBboxPatch((bx, by), bw, bh, boxstyle="round,pad=0,rounding_size=0.03",
                                        facecolor=BOX, edgecolor=INK2, lw=0.5, zorder=2))
    for m in nodes:
        px, py = P[m]; r = K * math.sqrt(size[m]) / 2
        ax.add_patch(Circle((px, py), r, facecolor=color, edgecolor="white", lw=0.3, zorder=3))
    if hub:
        px, py = P[hub]; r = K * math.sqrt(size[hub]) / 2
        ax.add_patch(Circle((px, py), r + 0.012, facecolor="none", edgecolor=INK, lw=1.0, zorder=4))
        ax.annotate(hub_label, (px, py + (r + 0.012) * (1 if hub_dy > 0 else -1)), xytext=(px + hub_dx, py + hub_dy),
                    fontsize=FS - 0.5, color=INK, va="center", ha="center", annotation_clip=False,
                    bbox=dict(boxstyle="square,pad=0.1", fc="white", ec="none"),
                    arrowprops=dict(arrowstyle="-", lw=0.4, color=INK, shrinkA=0, shrinkB=0), zorder=5)
    fig.text((x0 + width / 2) / fig.get_figwidth(), foot_y / FIGH, foot, ha="center", va="top",
             fontsize=FS - 0.5, color=INK)
    fig.text((x0 + width / 2) / fig.get_figwidth(), (y0top + 0.20) / FIGH, title, ha="center", va="bottom",
             fontsize=FS, fontweight="bold", color=color if color != GREY else "#6E6E6E")
    fig.text((x0 + width / 2) / fig.get_figwidth(), (y0top + 0.06) / FIGH, sub, ha="center", va="bottom",
             fontsize=FS - 0.5, color=INK2)
    return H


def main():
    D = json.load(open(DATA))
    s, m, u = D["s61"], D["m61"], D["up"]
    # Single: communities, unit lines scaled to the program's NLOC
    tot_lines = sum(s["comm_lines"].values())
    s_size = {c: v / tot_lines * s["nloc_total"] for c, v in s["comm_lines"].items()}
    s_edges = [tuple(e) for e in s["comm_edges"]]
    # Multi and upstream: files, lizard NLOC
    m_nodes = sorted(m["file_lines"]); m_size = {f: m["file_nloc"][f] for f in m_nodes}
    u_nodes = sorted(u["file_lines"]); u_size = {f: u["file_nloc"][f] for f in u_nodes}
    widths = (1.0, 1.85, 2.25); xs = (0.06, 1.24, 3.2)
    lays = [layout(sorted(s_size), s_edges, s_size, widths[0]),
            layout(m_nodes, [tuple(e) for e in m["file_edges"]], m_size, widths[1]),
            layout(u_nodes, [tuple(e) for e in u["file_edges"]], u_size, widths[2])]
    W = 5.5; head = 0.42; Hf = head + max(l[4] for l in lays) + 0.36
    fy = 0.26
    fig = plt.figure(figsize=(W, Hf))
    top = Hf - head
    fg_m, fg_u, cg_s = m["file_graph"], u["file_graph"], s["comm_graph"]
    pct = lambda x: f"{100 * x:.0f}%"
    s_share = sum(s_size[c] for c in cg_s["largest_scc_members"]) / s["nloc_total"]
    panel(fig, xs[0], top, widths[0], "Single-Ext.", f"{s['n_comm']} call-graph communities",
          f"{cg_s['largest_scc']} of {s['n_comm']} in one cycle\n({pct(s_share)} of lines)", lays[0], sorted(s_size), s_size, BLUE,
          foot_y=fy)
    panel(fig, xs[1], top, widths[1], "Multi-Ext.", f"{m['n_files']} files, {fg_m['layers']} layers",
          f"largest cycle: {fg_m['largest_scc']} files\n({pct(fg_m['largest_scc_nloc_share'])} of lines)", lays[1],
          m_nodes, m_size, ORANGE, hub=fg_m["hub"],
          hub_label=f"{fg_m['hub'].split('/')[-1]}, used by {fg_m['hub_in']}", hub_dy=0.15, hub_dx=-0.25, foot_y=fy)
    panel(fig, xs[2], top, widths[2], "Upstream (Rust)", f"{u['n_files']} files, {fg_u['layers']} layers",
          f"largest cycle: {fg_u['largest_scc']} files\n({pct(fg_u['largest_scc_nloc_share'])} of lines)", lays[2],
          u_nodes, u_size, GREY, hub=fg_u["hub"],
          hub_label=f"{fg_u['hub'].split('/')[-1]}, used by {fg_u['hub_in']}", hub_dy=-0.2, foot_y=fy)
    for ext in ("pdf", "png"):
        fig.savefig(OUT / f"{STEM}.{ext}", dpi=300)


if __name__ == "__main__":
    main()
