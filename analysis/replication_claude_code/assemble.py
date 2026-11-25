#!/usr/bin/env python3
"""Assembles the all-10 tables: scores (paper basis) + paper-method costs. Inputs: costs_paper_method.jsonl
and the hard-coded per-cell pass counts below, each traced to its source in RESULTS_CC_REPRO_ALL10_*.md."""
import json, os
D = os.path.dirname(os.path.abspath(__file__))
# (passed, total) final-snapshot counts. PB sources: official_pb_scores_tierAB.jsonl / firstbatch_table.json;
# jsonschema = tests_fixed re-score (exechost_outputs/pb/js_fixed_*); lightningcss Multi = s01-final re-score.
PB = {  # task: (Single, Multi, Haiku)
 "elfcat": ((564,564),(559,564),(564,564)), "hex": ((823,823),(823,823),(823,823)),
 "quinn": ((513,522),(521,522),(513,522)), "delta": (63.4, 80.7, 84.3), "solar": (72.9, 85.5, 81.5),
 "jsonschema": ((2909,2932),(2920,2932),(2912,2932)), "tuc": ((1194,1196),(1188,1196),(1194,1196)),
 "ripsecrets": ((595,611),(585,611),(596,611)), "lightningcss": ((2166,2828),(2692,2828),None),
 "i3-style": ((538,539),(538,539),(538,539))}
NL = {  # adjusted reward (per-file adjusted = official for every cell except synthetic Single)
 "verifiers": (138/171,142/171,133/171), "frontmatter": (54/55,54/55,54/55), "sqlparse": (456/461,460/461,460/461),
 "synthetic": (73/93,72/93,68/93), "flask-restful": (361/362,361/362,361/362),
 "pyquery": (67/74,70/74,71/74), "markdownify": (83/83,82/83,83/83), "markupsafe": (39/39,39/39,39/39),
 "autopep8": (559/564,559/564,544/564), "python-pathspec": (117/119,65/119,46/119)}
def pct(x):
    if x is None: return None
    return 100*x[0]/x[1] if isinstance(x, tuple) else x
cost = {}
for l in open(os.path.join(D, "costs_paper_method.jsonl")):
    r = json.loads(l); cost[(r["bench"], r["task"], r["setup"])] = r
S = ("Single", "Multi", "Haiku")
FIRST = {"ProgramBench": ["elfcat","hex","quinn","delta","solar"], "NL2Repo": ["verifiers","frontmatter","sqlparse","synthetic","flask-restful"]}
for bench, tab, scale in (("ProgramBench", PB, pct), ("NL2Repo", NL, lambda v: 100*v)):
    print(f"## {bench}")
    rows = {t: [scale(v) if v is not None else None for v in vals] for t, vals in tab.items()}
    for t, v in rows.items():
        c = [cost[(bench, t, s)]["usd"] for s in S]
        print(t, " / ".join("—" if x is None else f"{x:.1f}" for x in v), "| $", " / ".join(f"{x:.2f}" for x in c))
    for label, ts in (("first5", FIRST[bench]), ("second5", [t for t in tab if t not in FIRST[bench]]), ("all10", list(tab))):
        out = []
        for i, s in enumerate(S):
            vals = [rows[t][i] for t in ts if rows[t][i] is not None]
            out.append(f"{s} {sum(vals)/len(vals):.1f} (n={len(vals)})")
        cs = {s: sum(cost[(bench, t, s)]["usd"] for t in ts) for s in S}
        # Haiku mean over tasks with a Haiku score, and Single on the same tasks
        hs = [t for t in ts if rows[t][2] is not None]
        sh = sum(rows[t][0] for t in hs)/len(hs); mh = sum(rows[t][1] for t in hs)/len(hs)
        ch = {s: sum(cost[(bench, t, s)]["usd"] for t in hs) for s in S}
        print(label, "|", "; ".join(out), f"| M-S {sum(rows[t][1] for t in ts)/len(ts)-sum(rows[t][0] for t in ts)/len(ts):+.1f}",
              f"| cost S {cs['Single']:.2f} M {cs['Multi']:.2f} H {cs['Haiku']:.2f} M/S {cs['Multi']/cs['Single']:.2f} H/S {cs['Haiku']/cs['Single']:.2f}",
              f"| on Haiku-scored tasks (n={len(hs)}): S {sh:.1f} M {mh:.1f}, H/S cost {ch['Haiku']/ch['Single']:.2f}")
