#!/usr/bin/env python3
"""Aggregate selfcheck_runs_<variant>.jsonl into per-task cells, group medians and the story checks.

Cells: mean over the runs of a task x generation x setup (runs with a parse error or missing rollouts drop out).
Groups: group_by56 of rq2x_finals_20261019/rq2x_merged12_v5.csv (GPT-5.6 Sol Single-Continue headroom >= 5 = large;
stgit in neither); medians over tasks.  Scores (for the Spearman checks) = the same file (v3 run means / RQ2_report).
Rows per setup: Single, Multi (all agents), Multi main only, Single-Probe, Single-Continue to its first stop,
Single-Continue to its end (4 h).
  python3 aggregate.py [v2|v1]  -> selfcheck_cells_<v>.csv, selfcheck_groups_<v>.csv, selfcheck_story_<v>.txt
"""
import csv, json, os, statistics as st, sys
from collections import defaultdict

D = os.path.dirname(os.path.abspath(__file__))
V = sys.argv[1] if len(sys.argv) > 1 else "v2"
GENS = ["GPT-5.6", "GPT-6", "GPT-6.1"]
M12 = os.path.join(D, "../rq2x_finals_20261019/rq2x_merged12_v5.csv")

score, group = {}, {}
for r in csv.DictReader(open(M12)):
    t, g = r["task"], r["generation"]
    group[t] = r["group_by56"] or "none"
    for k, s in (("single", "Single"), ("multi", "Multi"), ("probe", "Single-Probe"), ("extended", "Single-Continue")):
        score[(t, g, s)] = float(r[k]) if r[k] not in ("", None) else None
TASKS = sorted(group, key=lambda t: (["large", "small", "none"].index(group[t]), t))

runs = [json.loads(l) for l in open(os.path.join(D, f"selfcheck_runs_{V}.jsonl"))]
ok = [r for r in runs if not r.get("error")]
bad = [r for r in runs if r.get("error")]

# metric rows: (row name, setup, field suffix, main_only)
ROWS = [("Single", "Single", "stop", False), ("Multi", "Multi", "stop", False), ("Multi (main)", "Multi", "stop", True),
        ("Single-Probe", "Single-Probe", "stop", False), ("Single-Continue @first stop", "Single-Continue", "stop", False),
        ("Single-Continue @4h", "Single-Continue", "end", False)]
FIELDS = ["cycles", "cmp", "refruns", "features_cmp", "stop_min"]


def val(r, field, tag, main):
    if field == "stop_min":
        return r["stop_min"] if tag == "stop" else r["end_min"]
    if field == "refruns" and main:
        return None
    k = f"{field}_main_{tag}" if main else f"{field}_{tag}"
    return r.get(k)


cells = {}   # (task, gen, row) -> {field: mean, n_runs}
for row, setup, tag, main in ROWS:
    by = defaultdict(list)
    for r in ok:
        if r["setup"] == setup:
            by[(r["task"], r["gen"])].append(r)
    for (t, g), rs in by.items():
        c = {"n_runs": len(rs)}
        for f in FIELDS:
            xs = [val(r, f, tag, main) for r in rs]
            xs = [x for x in xs if x is not None]
            c[f] = round(st.mean(xs), 2) if xs else None
        cells[(t, g, row)] = c

with open(os.path.join(D, f"selfcheck_cells_{V}.csv"), "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["task", "group_by56", "generation", "row", "n_runs", "cycles", "comparisons", "reference_runs", "features_compared", "minutes", "score"])
    for t in TASKS:
        for g in GENS:
            for row, setup, tag, main in ROWS:
                c = cells.get((t, g, row))
                if c:
                    sc = score.get((t, g, setup)) if row not in ("Multi (main)", "Single-Continue @first stop") else None
                    w.writerow([t, group[t], g, row, c["n_runs"], c["cycles"], c["cmp"], c["refruns"], c["features_cmp"], c["stop_min"],
                                "" if sc is None else round(sc, 1)])


def med(xs):
    xs = [x for x in xs if x is not None]
    return (round(st.median(xs), 1), len(xs)) if xs else (None, 0)


out = []
P = out.append
P(f"variant {V}: {len(ok)} runs parsed, {len(bad)} failed: " + "; ".join(f"{r['gen']} {r['setup']} {r['task']} {r['run']}: {r['error'][:80]}" for r in bad))
grows = []
for grp in ("all", "large", "small"):
    for g in GENS:
        ts = [t for t in TASKS if grp == "all" or group[t] == grp]
        for row, *_ in ROWS:
            rec = {"group": grp, "generation": g, "row": row}
            for f in FIELDS:
                m, n = med([cells.get((t, g, row), {}).get(f) for t in ts])
                rec[f], rec["n_" + f] = m, n
            grows.append(rec)
with open(os.path.join(D, f"selfcheck_groups_{V}.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(grows[0]))
    w.writeheader()
    w.writerows(grows)

P("\nMedians over tasks (task value = mean of its runs): cycles / comparisons / minutes at stop  [n tasks]")
for grp in ("all", "large", "small"):
    P(f"\n== group {grp}")
    P(f"{'row':30s}" + "".join(f"{g:>26s}" for g in GENS))
    for row, *_ in ROWS:
        s = f"{row:30s}"
        for g in GENS:
            r = next(x for x in grows if x["group"] == grp and x["generation"] == g and x["row"] == row)
            s += f"{str(r['cycles']):>8s}/{str(r['cmp']):>6s}/{str(r['stop_min']):>6s} [{r['n_cycles']:2d}]"
        P(s)


def spearman(x, y):
    def rk(v):
        o = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(o):
            j = i
            while j + 1 < len(o) and v[o[j + 1]] == v[o[i]]:
                j += 1
            for k in range(i, j + 1):
                r[o[k]] = (i + j) / 2
            i = j + 1
        return r
    if len(x) < 3:
        return None
    a, b = rk(x), rk(y)
    ma, mb = st.mean(a), st.mean(b)
    num = sum((p - ma) * (q - mb) for p, q in zip(a, b))
    den = (sum((p - ma) ** 2 for p in a) * sum((q - mb) ** 2 for q in b)) ** 0.5
    return round(num / den, 2) if den else None


P("\nMedians over tasks: runs of the reference program (any agent) / distinct features compared (delta, lightningcss, solar only)")
for grp in ("all", "large", "small"):
    P(f"== group {grp}")
    for row, *_ in ROWS:
        s = f"{row:30s}"
        for g in GENS:
            r = next(x for x in grows if x["group"] == grp and x["generation"] == g and x["row"] == row)
            s += f"{str(r['refruns']):>10s} / {str(r['features_cmp']):>6s} [{r['n_features_cmp']}]"
        P(s)

P("\nPer-task comparisons against Single (cycles; tasks where the setup's count is higher / total)")
CMPS = [("Multi", "Multi", "Multi"), ("Multi (main)", "Multi", "Multi"), ("Single-Probe", "Single-Probe", "Single-Probe"),
        ("Single-Continue @4h", "Single-Continue", "Single-Continue"), ("Single-Continue @first stop", "Single-Continue", None)]
pooled = []
for row, setup, sc_setup in CMPS:
    for g in GENS + ["all gens"]:
        gs = GENS if g == "all gens" else [g]
        hi = n = 0
        ratios, dc, ds, dcmp = [], [], [], []
        for gg in gs:
            for t in TASKS:
                a, b = cells.get((t, gg, "Single")), cells.get((t, gg, row))
                if not a or not b:
                    continue
                n += 1
                hi += b["cycles"] > a["cycles"]
                ratios.append((b["cycles"] + 1) / (a["cycles"] + 1))
                if sc_setup:
                    s0, s1 = score.get((t, gg, "Single")), score.get((t, gg, sc_setup))
                    if s0 is not None and s1 is not None:
                        dc.append(b["cycles"] - a["cycles"])
                        dcmp.append(b["cmp"] - a["cmp"])
                        ds.append(s1 - s0)
                        if g == "all gens" and row != "Multi (main)" and row != "Single-Continue @first stop":
                            pooled.append((row, t, gg, b["cycles"] - a["cycles"], b["cmp"] - a["cmp"], s1 - s0))
        rs = f" Spearman(dcycles, dscore) = {spearman(dc, ds)}, (dcomparisons, dscore) = {spearman(dcmp, ds)}, n = {len(ds)}" if sc_setup else ""
        P(f"{row:30s} {g:8s} higher on {hi}/{n}; median ratio (c+1)/(c_single+1) = {round(st.median(ratios), 2) if ratios else None};{rs}")
P(f"\nPooled over the three interventions x tasks x generations: Spearman(dcycles, dscore) = "
  f"{spearman([p[3] for p in pooled], [p[5] for p in pooled])}, (dcomparisons, dscore) = "
  f"{spearman([p[4] for p in pooled], [p[5] for p in pooled])}, n = {len(pooled)}")

P("\nSingle by generation (per task: cycles / comparisons / minutes)")
for t in TASKS:
    P(f"{t:13s} {group[t]:6s} " + "  ".join(
        f"{g}: " + ("/".join(str(cells[(t, g, 'Single')][f]) for f in ('cycles', 'cmp', 'stop_min')) if (t, g, "Single") in cells else "--")
        for g in GENS))
P("\nMulti / Single cycle ratio by generation (per task)")
for t in TASKS:
    s = []
    for g in GENS:
        a, b = cells.get((t, g, "Single")), cells.get((t, g, "Multi"))
        s.append(f"{g}: {round((b['cycles'] + 1) / (a['cycles'] + 1), 2) if a and b else '--'}")
    P(f"{t:13s} " + "  ".join(s))
open(os.path.join(D, f"selfcheck_story_{V}.txt"), "w").write("\n".join(out) + "\n")
print("\n".join(out))
