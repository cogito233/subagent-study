#!/usr/bin/env python3
"""NL2Repo random set 29 -> 30 tasks (owner 11-02): Table 3 NL2Repo column values with pytorch-grad-cam added, side by side with the
29-task values. Local, read-only on inputs; no model run.

Inputs
  run 1  : artifacts/traj/out/nl2repo-replay-curves-v1.json (Table 3 / Figure 2 source; S0, D20L R1-R3 of native-primary-replicate-v01,
           N20S V02R1-R3 of native-primary-sol-sol-amendment-v02; 29 tasks, no pytorch-grad-cam)
  xhigh  : ../p1nl2_xhigh_20261101/inputs/supp_replay_curves_all29.json (11-01 Multi (Same) xhigh-subagent rerun, 29 tasks)
  gradcam: inputs/gradcam_curves.json = replay of the pytorch-grad-cam runs, scored with the gated scorer (GATE_LOG.md, cand2):
           S0 R1 and D20L R1 = native-single-writer-v01-pytorch-grad-cam-{S0,D20L}-20260825-r1 (same agent config as the run-1 R1 cells;
           the only runs of this task, one per setup), N20SX R1 = nl2r30-nl2-n20sx-pytorch-grad-cam-<attempt> (11-02, xhigh subagents).
           No run-1 Multi (Same) (N20S, low subagents) run of pytorch-grad-cam exists.
Rules: as analyze_p1nl2.py (Table 3): snapshot score = 100 * (score_lo + score_hi) / 2 (adjusted); step hold; per task mean over its runs,
then mean over tasks. run-1 N20S math-verify / pdfplumber-stable R1 (503): left out of 5 min / $2 / $3 / curves, reruns in Final / 20 min /
duration / cost.
Usage: python3 analyze_nl2repo30.py  -> out_table3_nl2_30.md, out_fig2_inputs_30.json, out_gradcam_cells.csv"""
import csv, json
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RUN1 = ROOT / "artifacts/traj/out/nl2repo-replay-curves-v1.json"
XH = ROOT / "artifacts/analysis/p1nl2_xhigh_20261101/inputs/supp_replay_curves_all29.json"
GC = HERE / "inputs/gradcam_curves.json"
EXCL = {"math-verify/N20S/R1", "pdfplumber-stable/N20S/R1"}
RERUN = {"math-verify/N20S/R1": (85.9, 17.6, 6.30), "pdfplumber-stable/N20S/R1": (62.0, 19.2, 12.26)}
ARM = {"S0": "Single", "D20L": "Weaker", "N20S": "Same", "N20SX": "Same-xhigh"}


def load(path):
    out = []
    for c in json.loads(Path(path).read_text()):
        if c["arm"] not in ARM:
            continue
        pts = [(p["t_min"], 100 * (p["score_lo"] + p["score_hi"]) / 2, p.get("usd") or 0.0) for p in c["points"]]
        out.append(dict(key=c["key"], task=c["task"], arm=ARM[c["arm"]], rep=c["rep"], points=pts, final=pts[-1][1],
                        T=c["duration_min"], C=c["cost_total"]["usd"],
                        official=100 * c["official_reward"] if c.get("official_reward") is not None else None,
                        off_final=100 * (c["points"][-1]["off_lo"] + c["points"][-1]["off_hi"]) / 2 / c["points"][-1]["n_tests"]))
    return out


def at(points, x, k):
    s = 0.0
    for p in points:
        if p[k] <= x + 1e-9:
            s = p[1]
    return s


def tmean(cs, f):
    by = defaultdict(list)
    for c in cs:
        v = f(c)
        if v is not None:
            by[c["task"]].append(v)
    return (sum(sum(v) / len(v) for v in by.values()) / len(by), len(by)) if by else (None, 0)


base = load(RUN1) + load(XH)
gc = load(GC)
for c in base:
    assert c["task"] != "pytorch-grad-cam"


def split(cells):
    curve = [c for c in cells if c["key"] not in EXCL]
    rows = []
    for c in cells:
        if c["key"] in RERUN:
            f, T, C = RERUN[c["key"]]
            c = dict(c, points=[(T, f, C)], final=f, T=T, C=C)
        rows.append(c)
    return curve, rows


def column(curve, rows, arm):
    cc = [c for c in curve if c["arm"] == arm]
    rc = [c for c in rows if c["arm"] == arm]
    if not rc:
        return None
    r = {"n_tasks": tmean(rc, lambda c: c["final"])[1], "runs": len(rc)}
    r["m5"] = tmean(cc, lambda c: at(c["points"], 5, 0))[0]
    r["m20"] = tmean(rc, lambda c: at(c["points"], 20, 0))[0]
    r["final"] = tmean(rc, lambda c: c["final"])[0]
    r["T"] = tmean(rc, lambda c: c["T"])[0]
    r["C"] = tmean(rc, lambda c: c["C"])[0]
    r["usd2"] = tmean(cc, lambda c: at(c["points"], 2, 2))[0]
    r["usd3"] = tmean(cc, lambda c: at(c["points"], 3, 2))[0]
    return r


def fig(curve, arms):
    TGRID = [float(i) for i in range(0, 241)]
    CGRID = [round(0.25 * 1.05 ** i, 4) for i in range(0, 150) if 0.25 * 1.05 ** i <= 64]
    S = [c for c in curve if c["arm"] == "Single"]
    target = 0.8 * tmean(S, lambda c: c["points"][-1][1])[0]
    out = {"target80": target, "arms": {}}
    for a in arms:
        cs = [c for c in curve if c["arm"] == a]
        if not cs:
            continue
        d = {"final_mean_curve_cells": tmean(cs, lambda c: c["points"][-1][1])[0], "n_tasks": tmean(cs, lambda c: 0)[1]}
        for k, xs, name in ((0, TGRID, "time"), (2, CGRID, "cost")):
            ys = [tmean(cs, lambda c, x=x: at(c["points"], x, k))[0] for x in xs]
            d[name] = {"x": xs, "y": [round(y, 3) for y in ys]}
            d["reach80_" + ("min" if k == 0 else "usd")] = next((x for x, y in zip(xs, ys) if y >= target - 1e-9), None)
        out["arms"][a] = d
    return out


ARMS = ["Single", "Weaker", "Same", "Same-xhigh"]
c29, r29 = split(base)
c30, r30 = split(base + gc)
# hybrid (labelled): run-1 Multi (Same) on 29 tasks + the grad-cam xhigh run in the grad-cam slot (no run-1 grad-cam run exists)
gx = [dict(c, arm="Same") for c in gc if c["arm"] == "Same-xhigh"]
c30h, r30h = split([c for c in base if c["arm"] == "Same"] + gx)
cols = {
    ("Single", 29): column(c29, r29, "Single"), ("Single", 30): column(c30, r30, "Single"),
    ("Weaker", 29): column(c29, r29, "Weaker"), ("Weaker", 30): column(c30, r30, "Weaker"),
    ("Same", 29): column(c29, r29, "Same"), ("Same", 30): (lambda r: r if r and r["n_tasks"] == 30 else None)(column(c30, r30, "Same")),
    ("Same-hybrid", 30): column(c30h, r30h, "Same"),
    ("Same-xhigh", 29): column(c29, r29, "Same-xhigh"), ("Same-xhigh", 30): column(c30, r30, "Same-xhigh"),
}
f29, f30 = fig(c29, ARMS), fig(c30, ARMS)
f30["arms"]["Same-hybrid"] = fig(c30h + [c for c in c30 if c["arm"] == "Single"], ["Same"])["arms"]["Same"]
(HERE / "out_fig2_inputs_30.json").write_text(json.dumps({"29": f29, "30": f30}))

with open(HERE / "out_gradcam_cells.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["key", "arm", "final_adjusted", "final_official_rerun_count", "harbor_reward", "duration_min", "cost_usd", "points(t_min:score:usd)"])
    for c in gc:
        w.writerow([c["key"], c["arm"], f"{c['final']:.2f}", f"{c['off_final']:.2f}", "" if c["official"] is None else f"{c['official']:.2f}",
                    f"{c['T']:.2f}", f"{c['C']:.2f}", " ".join(f"{t:g}:{s:.1f}:{u:.2f}" for t, s, u in c["points"])])


def F(v, d=1):
    return "–" if v is None else f"{v:.{d}f}"


heads = [("Single", 29), ("Single", 30), ("Weaker", 29), ("Weaker", 30), ("Same", 29), ("Same", 30), ("Same-hybrid", 30),
         ("Same-xhigh", 29), ("Same-xhigh", 30)]
names = {"Single": "Single", "Weaker": "Multi (Weaker)", "Same": "Multi (Same) run 1", "Same-hybrid": "Multi (Same) run 1 + grad-cam xhigh (hybrid)",
         "Same-xhigh": "Multi (Same) xhigh"}
L = ["# NL2Repo Table 3 column, 29 vs 30 tasks (analyze_nl2repo30.py)", "",
     "| row | " + " | ".join(f"{names[a]}, {n}" for a, n in heads) + " |", "|---" * (len(heads) + 1) + "|"]
for k, name, d in (("m5", "5 minutes", 1), ("m20", "20 minutes", 1), ("final", "Final", 1), ("T", "Mean duration (min)", 1),
                   ("C", "Mean list-price cost (USD)", 2), ("usd2", "Score at $2", 1), ("usd3", "Score at $3", 1)):
    L.append(f"| {name} | " + " | ".join(F(cols[h][k], d) if cols[h] else "n/a" for h in heads) + " |")
L.append("| cost ratio vs Single (same n) | " + " | ".join(
    (f"{cols[h]['C'] / cols[('Single', h[1])]['C']:.2f}x" if cols[h] else "n/a") for h in heads) + " |")
L.append("| Final − Single (same n) | " + " | ".join(
    (f"{cols[h]['final'] - cols[('Single', h[1])]['final']:+.1f}" if cols[h] else "n/a") for h in heads) + " |")
L.append("| tasks / runs | " + " | ".join((f"{cols[h]['n_tasks']} / {cols[h]['runs']}" if cols[h] else "n/a") for h in heads) + " |")
L += ["", "`Multi (Same) run 1, 30`: n/a when no run-1 (low-subagent) pytorch-grad-cam run exists; the hybrid column fills that slot with the "
      "11-02 xhigh run and is shown only as a bound.", "",
      f"Figure 2: 80% of Single's mean final = {f29['target80']:.2f} (29) / {f30['target80']:.2f} (30)", "",
      "| arm | n | final mean (curve cells) | reach 80% (min) | reach 80% (USD) |", "|---|---|---|---|---|"]
for n, ff in ((29, f29), (30, f30)):
    for a, d in ff["arms"].items():
        L.append(f"| {a} | {d['n_tasks']} | {d['final_mean_curve_cells']:.2f} | {d['reach80_min']} | {d['reach80_usd']} |")
L += ["", "pytorch-grad-cam cells (gated scorer):", "", "| key | final (adjusted) | official-rerun count | duration (min) | cost (USD) |", "|---|---|---|---|---|"]
for c in gc:
    L.append(f"| {c['key']} | {c['final']:.1f} | {c['off_final']:.1f} | {c['T']:.1f} | {c['C']:.2f} |")
(HERE / "out_table3_nl2_30.md").write_text("\n".join(L) + "\n")
print("\n".join(L))
