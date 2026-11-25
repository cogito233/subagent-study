#!/usr/bin/env python3
"""rq2x16 (owner 11-02): copy of ../rq2x_pooled_20261102/difftests_pooled.py with the four new tasks (rumdl, typst, lazygit, broot):
their runs come from selfcheck_runs_v6_new4.jsonl (selfcheck_v6_new4.py, detector v6 unchanged). Env TASKSET=12 drops them (check).
Original docstring follows.
owner 10-23 xhigh batch: Table 5 differential-test rows (detector v6) with GPT-5.6 Sol Multi = the xhigh run only on the RQ1
tasks (run 2; delta: the run-3 rerun, selfcheck_runs_v6_delta_r3_20261023.jsonl), i.e. the Paper A run-1 Multi runs (subagents
at reasoning low) left out, as Table 5's scores (rq2x_finals_20261019/rq2x_xhigh_v12.py). Groups as Table 5: the twelve paper
tasks, 9 below 75 and 3 at 75 or more (rq2x_tasks_v6). Aggregation of difftests_v6_20261022.py: task value = mean over the task's
runs of cmp_stop; group value = median over tasks. Also prints the 5-task high group (with tuc, hex) of difftests_v6.
Outputs difftests_v7_xhigh_20261023.{csv,txt}; nothing overwritten."""
import json, os, statistics as st, sys, csv
from collections import defaultdict
D = "artifacts/analysis/selfcheck_rq2_20261020"; F = "artifacts/analysis/rq2x_finals_20261019"; sys.path.insert(0, F)
from rq2x_tasks_v6 import TASKS, GENS
grp = {r["task"]: r["group_s75"] for r in csv.DictReader(open(os.path.join(F, "rq2x_merged14_v12.csv"))) if r["generation"] == "GPT-5.6"}
RQ1T = {"delta", "doxygen", "solar", "jsonschema", "lightningcss", "stgit", "quinn", "tuc", "hex"}
runs = [json.loads(l) for f in ("selfcheck_runs_v6_20261022.jsonl", "selfcheck_runs_v6_delta_r3_20261023.jsonl") for l in open(os.path.join(D, f))]
H = "artifacts/analysis/rq2x_pooled16_20261102"; TASKSET = os.environ.get("TASKSET", "16"); NEW4 = ["rumdl", "typst", "lazygit", "broot"]
if TASKSET == "16":
    runs += [json.loads(l) for l in open(os.path.join(H, "selfcheck_runs_v6_new4.jsonl"))]
    TASKS = list(TASKS) + NEW4
    grp.update({r["task"]: r["group_s75"] for r in csv.DictReader(open(os.path.join(H, "merged16_new4.csv"))) if r["generation"] == "GPT-5.6"})
def keep(r, xhigh):
    if r.get("error"): return False
    if r["gen"] == "GPT-5.6" and r["setup"] == "Multi" and r["task"] in RQ1T:
        if not xhigh: return r["rep"] in (1, 2) and not (r["rep"] == 3)
        if r["kind"] == "papera": return False                     # run 1, subagents low
        if r["task"] == "delta": return r["rep"] == 3             # run 2 unscorable, run-3 rerun replaces it
    elif r["rep"] == 3 and r["task"] == "delta":
        return False
    return True
ROWS = [("Single", "Single"), ("Multi", "Multi"), ("Single-Probe", "Single-Probe")]
out = []; csvrows = []
for lab, xhigh in (("v6 as Table 5 (runs 1+2)", False), ("v7 xhigh only", True)):
    by = defaultdict(list)
    for r in runs:
        if keep(r, xhigh) and r.get("cmp_stop") is not None: by[(r["task"], r["gen"], r["setup"])].append(r["cmp_stop"])
    for gname, ts in ((f"all ({len(TASKS)})", list(TASKS)),):
        out.append(f"== {lab}: {gname}")
        for row, s in ROWS:
            vals = []
            for g in GENS:
                v = [st.mean(by[(t, g, s)]) for t in ts if by.get((t, g, s))]
                m = st.median(v) if v else None; vals.append(m)
                csvrows.append(dict(variant=lab, group=gname, generation=g, row=row, median=m, n_tasks=len(v)))
            out.append(f"  {row:13s} " + "  ".join(f"{g} {m}" for g, m in zip(GENS, vals)))
    out.append("  per task GPT-5.6 Multi below 75: " + ", ".join(f"{t} {st.mean(by[(t,'GPT-5.6','Multi')]):.1f}" for t in TASKS if grp[t]=='low' and by.get((t,'GPT-5.6','Multi'))))
open(f"{H}/difftests_pooled{TASKSET}.txt", "w").write("\n".join(out) + "\n")
with open(f"{H}/difftests_pooled{TASKSET}.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(csvrows[0])); w.writeheader(); w.writerows(csvrows)
print("\n".join(out))
