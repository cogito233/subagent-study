"""v6_20261109 (auditfix fold, not yet adopted): copy of fig_r1_curves_run2_20261108_v6.py; only the inputs change:
A = artifacts/analysis/supp30_auditfold_20261109 (PB jp2a single-test reruns folded; NL2Repo boto re-replayed with pytest in the verifier).
NL2Repo json = nl2repo30/out_fig2_inputs_auditfix_20261109<NLSUF>.json; env NLSUF selects the boto N20SX-final variant.
Output: figures/fig_r1_curves_run2_v6_20261109<NLSUF>{,_time,_cost}.{pdf,png}."""
"""v6 (11-08): copy of v5. The combined time+cost figure goes into the body (owner 11-08), so (a) the in-panel "80% of Single's final" label is dropped in every variant (it ran into the curves; the caption defines the dotted line) and (b) the cost-ratio label uses Table 3's ratio of mean costs (NL2Repo 3.83, ProgramBench 3.22) instead of the ratio of the mean cost curves (3.9 / 3.2), so figure and table agree."""
#!/usr/bin/env python3
"""v5 (11-05): copy of fig_r1_curves_run2_20261104_v4.py; only the inputs change: NL2Repo = nl2repo30/out_fig2_inputs_hardrepl_20261104.json
(cookiecutter replaces pytorch-grad-cam; replaces out_fig2_inputs_gc3_20261104.json); ProgramBench = out_fig2_pb_run2_inputs_20261104_v3.json as
regenerated 11-05 (regen_qfix_20261104.sh). The cost-only figure drops the in-panel '80% of Single's final' label (it overlapped the Multi (Same) curve and dot; the caption defines the dotted line).
Output: figures/fig_r1_curves_run2_20261105_v5{,_time,_cost}.{pdf,png}.
--- v4 docstring ---
v4 (11-04, owner): split v3 into one row per figure: ROW=cost -> body Figure fig:r1cost (RQ1); ROW=time -> appendix fig:r1curves.
Data, palette, marks and sizes as v3.
--- v3 docstring ---
Appendix curves figure (fig:r1curves) v3 (11-04): copy of fig_r1_curves_run2_20261103_v2.py; the only change is the ProgramBench
Multi (Weaker Subagent) curve, now from the run-2 Weaker rerun (30 tasks, g56x-weaker-r2*-20261103; inputs from
artifacts/analysis/supp30_20261103/tab3_weaker_r2_20261104_v1.py -> out_fig2_pb_run2_inputs_20261104_v3.json), and the in-panel
"Weaker Subagent: run 1" note is gone (it only printed when the Weaker arm was run 1); NL2Repo Single / Weaker now include the
pytorch-grad-cam R2 / R3 runs (nl2repo30/analyze_nl2repo30_gc3_20261104.py -> out_fig2_inputs_gc3_20261104.json). Owner 11-03: figures edited directly.
--- v2 docstring ---
Figure 2 (fig:r1) v2: GPT-5.6 Sol run 2 (owner 11-03, DECISIONS.md "Table 3 与 Table 4 的 GPT-5.6 统一用第 2 次重复"; figures are
edited directly, captions go through cards). Copy of fig_r1_curves_30tasks_20261103_v1.py (same layout, palette, marks, sizes, fonts);
only the data source and one in-panel note change.
  NL2Repo, GPT-5.6 Sol: artifacts/analysis/supp30_20261103/nl2repo30/out_fig2_inputs.json, arms Single / Weaker (run 1, 30 tasks)
    and Multi (Same) = arm "Same-xhigh" (xhigh-subagent batch, 30 tasks; the new Table 3 column).
  ProgramBench, GPT-5.6 Sol: artifacts/analysis/supp30_20261103/out_fig2_pb_run2_inputs_20261103_v1.json
    (tab3_fig2_run2_20261103_v1.py): Single / Multi (Same) = run 2, 30 tasks; Multi (Weaker) = run 1 (only run that has it),
    27 tasks (Table 3's 28 without jsonschema); marked in the panel ("Weaker Subagent: run 1"). 80% target = run-2 Single.
Output: paper/venue-issta/figures/fig_r1_curves_run2_20261103_v2.{pdf,png}"""
import json
from pathlib import Path
import sys
import matplotlib
matplotlib.use("pdf")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parents[3]
FIG = Path(__file__).resolve().parents[1] / "figures"
import os
NLSUF = os.environ.get("NLSUF", "")
A = ROOT / "artifacts/analysis/supp30_auditfold_20261109"
NLD = json.loads((A / f"nl2repo30/out_fig2_inputs_auditfix_20261109{NLSUF}.json").read_text())   # v5: cookiecutter replaces pytorch-grad-cam
NLD["arms"]["Same"] = NLD["arms"]["Same-xhigh"]          # Multi (Same) = xhigh-subagent batch (Table 3)
COLS = [(NLD, "NL2Repo, GPT-5.6 Sol", 60),
        (json.loads((A / "out_fig2_pb_run2_inputs_20261104_v3.json").read_text()), "ProgramBench, GPT-5.6 Sol", 60)]
ARMS = [("Single", "Single", "#4C78A8", "-", 1.5), ("Weaker", "Multi (Weaker Subagent)", "#8C3A0E", "--", 1.1),
        ("Same", "Multi (Same Subagent)", "#F58518", "-", 1.5)]
INK, INK2, GRID = "#222222", "#555555", "#E6E6E6"
plt.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"], "font.size": 7,
                     "axes.labelsize": 7, "xtick.labelsize": 6.5, "ytick.labelsize": 6.5, "legend.fontsize": 6.5,
                     "axes.spines.top": False, "axes.spines.right": False, "axes.linewidth": 0.6, "pdf.fonttype": 42,
                     "axes.unicode_minus": False})
n = len(COLS)
ROWS = (sys.argv[1],) if len(sys.argv) > 1 else ("time", "cost")
FS = 6
fig, axes = plt.subplots(len(ROWS), n, figsize=(11.2 / 2.54, (6.3 if len(ROWS) == 2 else 3.5) / 2.54), squeeze=False)
for j, (D, title, tmax) in enumerate(COLS):
    target = D["target80"]
    for row, key in enumerate(ROWS):
        a = axes[row][j]
        a.axhline(target, color=INK2, lw=0.6, ls=":", zorder=1)
        for arm, label, colour, ls, lw in ARMS:
            d = D["arms"][arm]
            a.plot(d[key]["x"], d[key]["y"], color=colour, ls=ls, lw=lw, label=label, zorder=3)
            if arm == "Weaker":
                continue
            hit = d["reach80_min" if key == "time" else "reach80_usd"]
            if hit is not None:
                a.plot([hit], [target], "o", color=colour, ms=3.6, mec="white", mew=0.6, zorder=5)
        if key == "time":
            a.set_xlim(0, tmax); a.set_xticks(range(0, tmax + 1, 15)); a.set_xlabel("Agent working time (min)")
        else:
            a.set_xscale("log"); a.set_xlim(0.25, 64)
            a.set_xticks([0.25, 1, 4, 16, 64]); a.set_xticklabels(["0.25", "1", "4", "16", "64"])
            a.minorticks_off(); a.set_xlabel("List-price cost (USD, log)")
        a.set_ylim(0, 100); a.set_yticks([0, 25, 50, 75, 100])
        if j == 0:
            a.set_ylabel("Mean score (%)")
        else:
            a.set_yticklabels([])
        a.grid(axis="y", color=GRID, lw=0.5)
        if row == 0:
            a.set_title(title, loc="left", fontsize=7)
    s_hit, m_hit = D["arms"]["Single"]["reach80_min"], D["arms"]["Same"]["reach80_min"]
    TR = ROWS.index("time") if "time" in ROWS else None
    CR = ROWS.index("cost") if "cost" in ROWS else None
    if TR is not None:
      axes[TR][j].text(tmax * 0.97, 4, f"reach 80%:\nSame Subagent {m_hit:.0f} min\nSingle {s_hit:.0f} min",
                    ha="right", va="bottom", fontsize=FS, color=INK)
    if TR is not None and D["arms"]["Weaker"].get("run") == "run 1":
        axes[TR][j].text(1.0, 98, "Weaker Subagent:\nrun 1, %d tasks" % D["arms"]["Weaker"]["n_tasks"], ha="left", va="top", fontsize=5.8,
                        color="#8C3A0E")
    if j == 0:
        xs = tmax * 0.97 if TR == 0 else 60
        if False:   # v6: no in-panel 80% label in any variant; v5: the cost-only figure has no in-panel 80% label (it ran into the Same curve and its dot; the caption defines the line)
            axes[0][0].text(xs, target - 1.0, "80% of Single's final", fontsize=5.8, color=INK2, va="top", ha="right")
    r = D["arms"]["Same"]["mean_cost_curve_cells"] / D["arms"]["Single"]["mean_cost_curve_cells"]
    r = {"NL2Repo": 3.83, "ProgramBench": 3.22}[title.split(",")[0]]   # v6: Table 3 ratios
    if CR is not None:
      axes[CR][j].text(0.97, 0.04, f"cost per run:\nSame Subagent\n{r:.1f}× Single", transform=axes[CR][j].transAxes,
                    ha="right", va="bottom", fontsize=FS, color=INK)
    print(title, "target80", round(target, 2), {a: (D["arms"][a]["reach80_min"], D["arms"][a]["reach80_usd"]) for a in D["arms"]}, f"cost x {r:.2f}")
h, l = axes[0][0].get_legend_handles_labels()
order = [0, 2, 1]
h, l = [h[i] for i in order], [l[i].replace(" (", "\n(") for i in order]
LEGX = 0.765
fig.legend(h, l, loc="center left", bbox_to_anchor=(LEGX, 0.5), ncol=1, frameon=False, fontsize=6.5, handlelength=1.5,
           handletextpad=0.5, labelspacing=1.0, borderaxespad=0.0)
fig.tight_layout(pad=0.3, h_pad=0.6, w_pad=0.5, rect=(0, 0, LEGX, 1.0))
OUT = "fig_r1_curves_run2_v6_20261109" + NLSUF + ("_" + "_".join(ROWS) if len(ROWS) == 1 else "")
fig.savefig(FIG / (OUT + ".pdf"))
fig.savefig(FIG / (OUT + ".png"), dpi=250)
print(FIG / (OUT + ".pdf"))
