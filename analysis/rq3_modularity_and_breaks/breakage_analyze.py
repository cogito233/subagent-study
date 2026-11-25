#!/usr/bin/env python3
"""Runs whose final snapshot does not build, after the 11-03 supplement (local; inputs cells.json, vecs.jsonl from
extract_remote.py, ../breakage_20261019/per_run.csv for the long runs, ../supp30_20261103/out_rq1_pertask_30_PB-6.1.csv).

Definition (same as ../breakage_20261019/pairs.py, final_build.csv): valid snapshots = all scored snapshots except
verifier_timeout (infra); missing_compile_sh / compile_failed / not_installable score 0 (agent-caused). final = last valid
snapshot by elapsed time, best = max over valid snapshots. A run "does not build at the end" when final == 0 and best > 0
(it built and passed tests earlier, then lost the build). A run that never built (best == 0) is listed separately.
Score per snapshot = active-test pass share when the task definition is on disk (as 10-19), else result.json
n_passed / n_tests (the 12 tasks added on 10-21 have no task file in the datasets dir; build status is unaffected).
Score-only rows (GPT-5.6 Sol RQ1 run 1 Single, replay only) take their recorded final.
Long runs: the non-natural-stop rows of ../breakage_20261019/per_run.csv, unchanged (finished runs), with the same
EXCLUDED notes; RQ2's 4 h Single-Extended rows are reported separately because RQ2 no longer reports Single-Extended.
Writes out.json, out.md, per_run.csv."""
import csv, json, collections, statistics as st
from pathlib import Path
H = Path(__file__).resolve().parent; AN = H.parent
AGENT = ("missing_compile_sh", "compile_failed", "not_installable")
cells = {c["path"]: c for c in json.load(open(H / "cells.json"))}
# Checked by hand on exechost 11-04 (read-only): every natural-stop final with score 0 has the agent's last commit in the
# downloaded workspace's .git with compile.sh and the product code, while the working tree of that download lacks them
# (git status: tracked files deleted). The agent's last actions were the commit and the stop; so these finals are lost in
# the final-workspace download, not broken by the agent.
CAPTURE = {
 "6.1 Multi elfcat (RQ1)": "agent HEAD efd3963 has 13 files incl. compile.sh; downloaded tree lacks compile.sh, main.go, cli.go",
 "6.1 Multi errcheck (RQ1)": "agent HEAD 445dede has compile.sh + implementation/*.go (committed at 11:17, then stop); downloaded tree: README.md + .observations only, git status shows them deleted",
 "6.1 Single-Probe broot r2 (RQ2)": "agent HEAD 4c1cf80 has 242 files incl. compile.sh; downloaded tree: .observations, README.md, tests; 25-110 min snapshots built and ran tests (verifier_timeout, shards with passes)",
 "6.1 Multi broot r2 (RQ2)": "agent HEAD 7efb755 has 250 files incl. compile.sh; downloaded tree lacks compile.sh; periodic snapshots stop at 10 min",
}
OLD = {r["cell"]: r for r in csv.DictReader(open(AN / "breakage_20261019/per_run.csv"))}
rows = []
for l in open(H / "vecs.jsonl"):
    r = json.loads(l); c = cells[r["cell"]]; n = r["n_tests"]; pts = []
    for s in r["snaps"]:
        if s["err"] == "verifier_timeout": continue
        if s["err"] in AGENT: sc = 0.0
        elif s["vec"] is not None and n: sc = 100 * s["vec"].count("P") / n
        elif s["n_passed"] is not None and s["n_tests_res"]: sc = 100 * s["n_passed"] / s["n_tests_res"]
        else: continue
        pts.append((s["min"], sc, s["ck"], s["err"]))
    if not pts:
        o = OLD.get(r["cell"])   # old layout (evaluations/<ck>/raw/...), read by the 10-19 extractor
        if o and o.get("final"):
            rows.append(dict(c, final=float(o["final"]), best=float(o["best"]), final_ck="(10-19 per_run)", final_err=None,
                             n_valid=int(o["n_snaps"]), best_ck=None, note="old layout: 10-19 per_run.csv row")); continue
        rows.append(dict(c, final=None, best=None, final_ck=None, final_err=None, n_valid=0, best_ck=None, note="no valid snapshot")); continue
    fin = pts[-1]; b = max(pts, key=lambda p: p[1])
    rows.append(dict(c, final=round(fin[1], 2), best=round(b[1], 2), final_ck=fin[2], final_err=fin[3], n_valid=len(pts),
                     best_ck=b[2], best_min=round(b[0], 1), final_min=round(fin[0], 1),
                     last_ck_valid=fin[2] == r["last_ck"] or fin[2] == "s01-final-workspace",
                     tail=[(round(p[0]), round(p[1], 1), p[3]) for p in pts[-4:]], note=""))
for c in cells.values():
    if c.get("score_only") is not None:
        rows.append(dict(c, final=c["score_only"], best=c["score_only"], final_ck="(replay final)", final_err=None, n_valid=None, note="score-only (RQ1 run 1, replay)"))
nat = rows
lost = [r for r in nat if r["final"] == 0 and (r["best"] or 0) > 0]
never = [r for r in nat if r["final"] == 0 and not (r["best"] or 0) > 0]
nofin = [r for r in nat if r["final"] is None]
fam = lambda r: r["setup"]
nat_n = collections.Counter(fam(r) for r in nat if r["final"] is not None)
nat_lost = collections.Counter(fam(r) for r in lost)
# ---- long runs from 10-19 (unchanged)
L = [r for r in csv.DictReader(open(AN / "breakage_20261019/per_run.csv")) if r["setup"] not in ("Single", "Single-Probe", "Multi")]
Lok = [r for r in L if r.get("final") and not r["note"].startswith("EXCLUDED")]
def lfam(r): return "Multi-Extended" if r["setup"].startswith("Multi") else ("Single-Extended (RQ2 4 h)" if r["sets"].startswith("rq2") else "Single-Extended (long)")
long_n = collections.Counter(lfam(r) for r in Lok)
long_lost = [r for r in Lok if float(r["final"]) == 0 and float(r["best"]) > 0]
# ---- RQ1 GPT-6.1 Sol Multi - Single
P61 = list(csv.DictReader(open(AN / "supp30_20261103/out_rq1_pertask_30_PB-6.1.csv")))
d = {r["task"]: float(r["Same"]) - float(r["Single"]) for r in P61}
m_all = st.mean(d.values()); m_ex = st.mean(v for t, v in d.items() if t not in ("elfcat", "errcheck"))
side = lambda s: "Multi" if s.startswith("Multi") else "Single"
tot = collections.Counter()
scored_nat = collections.Counter(fam(r) for r in nat if r["final"] is not None and r.get("score_only") is None)
for k, v in nat_n.items(): tot[side(k)] += v
for k, v in long_n.items(): tot[side(k) + ("" if "RQ2 4 h" not in k else " (RQ2 4h)")] += v
out = dict(
    natural_stop=dict(runs=dict(nat_n), lost_build=dict(nat_lost),
                      lost_build_runs=[{k: r.get(k) for k in ("gen", "setup", "task", "use", "path", "best", "best_ck", "best_min", "final", "final_ck", "final_err", "tail")} for r in lost],
                      never_built=[{k: r.get(k) for k in ("gen", "setup", "task", "use", "path", "final_err", "n_valid")} for r in never],
                      no_valid_snapshot=[{k: r.get(k) for k in ("gen", "setup", "task", "path")} for r in nofin]),
    long_runs_1019=dict(runs=dict(long_n), lost_build=[{k: r[k] for k in ("gen", "setup", "sets", "task", "cell", "best", "final")} for r in long_lost],
                        excluded=len(L) - len(Lok)),
    totals=dict(tot),
    snapshot_scored=dict(natural=dict(scored_nat), long=dict(long_n),
                         multi=scored_nat["Multi"] + long_n["Multi-Extended"],
                         single_side=scored_nat["Single"] + scored_nat["Single-Probe"] + long_n["Single-Extended (long)"] + long_n["Single-Extended (RQ2 4 h)"],
                         single_side_without_rq2_4h=scored_nat["Single"] + scored_nat["Single-Probe"] + long_n["Single-Extended (long)"]),
    capture_check=CAPTURE,
    rq1_g61_multi_minus_single=dict(mean_all=round(m_all, 2), n_all=len(d), mean_without_elfcat_errcheck=round(m_ex, 2), n_without=len(d) - 2,
                                    elfcat=round(d["elfcat"], 2), errcheck=round(d["errcheck"], 2)))
json.dump(out, open(H / "out.json", "w"), indent=1)
with open(H / "per_run.csv", "w") as f:
    cols = ["gen", "setup", "task", "use", "path", "tag", "n_valid", "best", "best_ck", "final", "final_ck", "final_err", "note"]
    w = csv.DictWriter(f, cols, extrasaction="ignore"); w.writeheader()
    for r in sorted(nat, key=lambda r: (r["gen"], r["setup"], r["task"], r["path"])): w.writerow({**r, "use": "+".join(r["use"])})
print(json.dumps(out, indent=1))
