#!/usr/bin/env python3
"""Pick the snapshots of the RQ3 long runs to measure (local, read-only on existing data).

Series (score, list-price USD and checkpoint id per scored snapshot):
  GPT-5.6 Sol: the Figure 4 pipeline itself (paper/merged-v2-zh/figures/src/make_figs_plateau_cycles_1002b_rename1019.py,
               B.snapshots_cut), i.e. the same snapshots and the same solar Multi-Extended cut at 2.3 h as the figure.
  GPT-6.1 Sol: numbers1017/RQ3cost/extract_out.json rows (the source of curves.json for these runs).
Readings per (generation, task):
  M     Multi-Extended's final snapshot (5.6 solar: the 2.3 h cut, s01-t008400-0014). Score = last scored snapshot
        (6.1 delta: its final evaluation timed out; score of the 3.2 h snapshot, 94.1, as in the paper).
  S_eqc Single-Extended's last scored snapshot with cumulative USD <= Multi-Extended's total spend.
  S_eqs Single-Extended's first scored snapshot with score >= M's score; if none, its best-scoring snapshot (flag never_reached).
  S_fin Single-Extended's final snapshot.
  M_eqc sensitivity: where Single-Extended spends clearly less (<90 %) in total than Multi-Extended (5.6 delta), Multi-Extended's last scored
        snapshot with USD <= Single's total (the paper's dashed equal-spend line).
Writes selections.json.
"""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "../../.."))
P = "<RUNNER>/artifacts/programbench-codex"
TASKDIR = {"delta": "dandavison__delta.acd758f", "lightningcss": "parcel-bundler__lightningcss.aa2ed1e", "solar": "paradigmxyz__solar.5190d0e"}

# 5.6 runs of Figure 4 (same as structmetrics_20261019/build_cells.py RQ3 and plateau_cycles_1002.json 'cell')
RUN56 = {("delta", "S"): "solo/gpt-5.6-sol/codex20h-nudged-20260921", ("delta", "M"): "speedmax/gpt-5.6-sol/codex20h-speedmax-r2-20260925",
         ("lightningcss", "S"): "solo/gpt-5.6-sol/lh20-r1-20260926", ("lightningcss", "M"): "speedmax/gpt-5.6-sol/lh4-r1-20260926",
         ("solar", "S"): "solo/gpt-5.6-sol/lh20-r1-20260926", ("solar", "M"): "speedmax/gpt-5.6-sol/lh4-r1-20260926"}

def series56():
    sys.path.insert(0, f"{REPO}/paper/merged-v2-zh/figures/src")
    import make_figs_plateau_cycles_1002b_rename1019 as B
    cache = json.load(open(B.C.LOOPS_JSON))
    out = {}
    for t in TASKDIR:
        for k, arm in (("S", "Single"), ("M", "Max-parallel")):
            pts = B.snapshots_cut(t, arm, cache)[2]
            out[(t, k)] = dict(run=RUN56[(t, k)], pts=[dict(ckpt=p["ckpt"], h=p["h"], usd=p["usd"], score=p["pts"]) for p in pts])
    return out

def series61():
    E = json.load(open(f"{REPO}/artifacts/analysis/numbers1017/RQ3cost/extract_out.json"))
    out = {}
    for key, v in E.items():
        run, t = key.split("|")
        if "g61rq3" not in run: continue
        k = "M" if run.startswith("speedmax") else "S"
        pts = [dict(ckpt=r[0], h=(r[2] or 0) / 3600, usd=r[7], score=round(100 * r[4] / r[5], 3))
               for r in v["rows"] if r[4] is not None and r[5]]
        out[(t, k)] = dict(run=run, pts=pts, total_usd=v["total_usd"], last_ckpt=v["rows"][-1][0])
    return out

def pick(gen, S, M):
    sp, mp = S["pts"], M["pts"]
    m_last = mp[-1]
    m_ckpt = M.get("last_ckpt", m_last["ckpt"])            # 6.1: structure of the final tree even if its eval timed out
    m_usd = M.get("total_usd", m_last["usd"])
    s_total = S.get("total_usd", sp[-1]["usd"])
    sel = {}
    sel["M"] = dict(ckpt=m_ckpt, usd=m_usd, score=m_last["score"], h=m_last["h"], score_ckpt=m_last["ckpt"])
    eqc = [p for p in sp if p["usd"] <= m_usd + 1e-9][-1]
    sel["S_eqc"] = dict(eqc)
    reach = [p for p in sp if p["score"] >= m_last["score"] - 1e-9]
    if reach: sel["S_eqs"] = dict(reach[0], never_reached=False)
    else: sel["S_eqs"] = dict(max(sp, key=lambda p: (p["score"], -p["usd"])), never_reached=True)
    sel["S_fin"] = dict(ckpt=S.get("last_ckpt", sp[-1]["ckpt"]), usd=s_total, score=sp[-1]["score"], h=sp[-1]["h"], score_ckpt=sp[-1]["ckpt"])
    if s_total < 0.9 * m_usd:   # Single clearly cheaper in total (5.6 delta only; 6.1 differs by < 1 %)
        sel["M_eqc"] = dict([p for p in mp if p["usd"] <= s_total + 1e-9][-1])
    return sel

out = []
for gen, ser in (("5.6", series56()), ("6.1", series61())):
    for t in TASKDIR:
        S, M = ser[(t, "S")], ser[(t, "M")]
        for role, d in pick(gen, S, M).items():
            run = (M if role.startswith("M") else S)["run"]
            out.append(dict(gen=gen, task=t, role=role, run=run, path=f"{P}/{run}/instances/{TASKDIR[t]}", **d))
json.dump(out, open(f"{HERE}/selections.json", "w"), indent=1)
for r in out:
    print(f"{r['gen']:4s} {r['task']:13s} {r['role']:6s} {r['ckpt']:22s} h={r['h']:6.2f} usd={r['usd']:8.1f} score={r['score']:6.2f}"
          + (" NEVER_REACHED" if r.get("never_reached") else ""))
