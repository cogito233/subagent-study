#!/usr/bin/env python3
"""supp30 (2026-11-03) v1: early-lead measures, Single vs Multi (Same Subagent), RQ1 random tasks. Analysis only (no paper edit).
Local, read-only on inputs; writes only out_earlylead_20261103_v1.{md,json} next to this script. No model run.
Numbers = 11-03 11:34 basis (common_supp30.load_all(), variant base; the queue-v4 reruns of 13 GPT-5.6 Multi runs are NOT in).

The measure list and the lead rules are fixed in MEASURES / RULES below and printed at the top of the output BEFORE anything is
computed (owner 11-03: define first, report every candidate). Nothing in them was chosen after looking at the results.

Comparisons (Single vs Multi (Same Subagent), GPT-5.6 / 6 / 6.1 Sol, xhigh main agent):
  PB-5.6-r2   ProgramBench GPT-5.6 Sol run 2 (subagents xhigh; Table 4 / new Table 3), 30 tasks
  PB-5.6-r1   ProgramBench GPT-5.6 Sol run 1 (subagents low), 28 tasks with scored finals minus jsonschema (old-snapshot pytest -x
              basis, as Table 3's time rows) = 27
  PB-6        ProgramBench GPT-6 Sol, 30 tasks
  PB-6.1      ProgramBench GPT-6.1 Sol, 29 tasks (dutree finals unscored)
  NL2-xhigh   NL2Repo GPT-5.6 Sol, Single (run 1, 3 runs per task) vs Multi (Same) xhigh batch (1 run per task), 30 tasks;
              snapshot score = 100 * (score_lo + score_hi) / 2 as Table 3
Resolution: every run, both benchmarks, is scored on snapshots taken every 5 minutes plus the final one (curve-lane snapshots are
logged 0.0-0.1 min after the tick). A time measure cannot resolve differences below 5 minutes.
Conventions: score at time T = last scored snapshot with t <= T + 1 min (Table 3/4's 20-min rule, tolerance for the logging lag),
0 before the first; a run that has stopped holds its final score. Score at cost $x = last snapshot with cumulative list-price
USD <= x. Several runs of one task (NL2Repo Single) are averaged per task first; every statistic is then over tasks."""
import json, random, sys
from collections import defaultdict
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import common_supp30 as S
AX = S.AX
from common import at

TIMES = [5, 10, 15, 20, 30, 45, 60]
COSTS = [1, 2, 3, 5]
FRACS = [0.5, 0.8, 0.95]
MEASURES = [
    "A. mean score over tasks at T = 5/10/15/20/30/45/60 min (paired bootstrap 95% CI of Multi − Single, 4000 resamples of tasks, seed 1103)",
    "B. median over tasks of the per-task score at the same T",
    "C. share of tasks with Multi > Single at the same T (also Single > Multi; ties = equal scores, e.g. both 0)",
    "D. per-task time to reach 50% / 80% / 95% of that run's OWN final score (first snapshot >= fraction x final; per run, averaged "
    "over runs of a task), median over tasks; runs with final 0 are left out of that task",
    "E. area under the per-task score-time curve over the first 30 and 60 min, divided by the window (= time-averaged score, "
    "exact step integral, no tolerance), mean over tasks (paired bootstrap CI)",
    "F. equal cost: mean / median / share Multi > Single of the score at $1 / $2 / $3 / $5 (list-price USD)",
    "R. reference, already in the paper: time for the MEAN curve to reach 80% of Single's mean final (1-min grid, as Figure 2)",
]
RULES = [
    "Who leads, score measures (A, B, E, F mean/median): Multi if Multi − Single >= +1.0 point, Single if <= −1.0, else '≈'.",
    "Who leads, share measures (C, F share): the side that wins on more tasks; '≈' if the two counts differ by <= 1 task.",
    "Who leads, time measures (D, R): the side with the smaller time if the gap is >= one snapshot interval (5 min; >= 4.9 to absorb the 0.0-0.1 min logging lag), else '≈'.",
    "A mean-difference lead whose bootstrap CI includes 0 is marked '(CI∋0)'.",
    "Robust = same leader (not '≈') in all five comparisons; 'Multi in GPT-5.6 runs only' etc. are spelled out.",
]


# ---------------------------------------------------------------- data
def pb_sets():
    ex, nw, log = S.load_all()
    allc = ex + nw
    base15 = sorted({c["task"] for c in ex if c["group"] == "PB-6"})
    T30 = base15 + sorted({c["task"] for c in nw})
    out = {}
    for g, excl in (("PB-5.6-r2", ()), ("PB-5.6-r1", ("jsonschema",)), ("PB-6", ()), ("PB-6.1", ())):
        ts = [t for t in AX.complete_tasks(allc, g, T30) if t not in excl]
        d = {}
        for t in ts:
            d[t] = {s: [list(map(tuple, c["points"])) for c in allc if c["group"] == g and c["task"] == t and c["setup"] == s] for s in ("Single", "Same")}
        out[g] = d
    return out


def nl2_set():
    N = HERE / "nl2repo30/inputs"
    d = defaultdict(lambda: {"Single": [], "Same": []})
    for f, arm, name in (("run1_curves_30.json", "S0", "Single"), ("xhigh_curves_30.json", "N20SX", "Same")):
        for c in json.loads((N / f).read_text()):
            if c["arm"] != arm:
                continue
            d[c["task"]][name].append([(p["t_min"], 100 * (p["score_lo"] + p["score_hi"]) / 2, p.get("usd") or 0.0) for p in c["points"]])
    return dict(d)


# ---------------------------------------------------------------- measures
def mean(v):
    v = [x for x in v if x is not None]
    return sum(v) / len(v) if v else None


def median(v):
    v = sorted(x for x in v if x is not None)
    n = len(v)
    return None if not n else (v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2)


def task_val(runs, f):
    return mean([f(p) for p in runs])


def auc(p, W):
    s, area, last_t = 0.0, 0.0, 0.0
    for t, sc, _ in p:
        if t >= W:
            break
        area += s * (t - last_t); s, last_t = sc, t
    area += s * (W - last_t)
    return area / W


def reach_own(p, f):
    fin = p[-1][1]
    if fin <= 0:
        return None
    return next(t for t, sc, _ in p if sc >= f * fin - 1e-9)


def boot(diffs, n=4000, seed=1103):
    r = random.Random(seed); k = len(diffs); m = []
    for _ in range(n):
        m.append(sum(diffs[r.randrange(k)] for _ in range(k)) / k)
    m.sort()
    return m[int(0.025 * n)], m[int(0.975 * n) - 1]


def lead_score(d, ci=None):
    s = "Multi" if d >= 1.0 else ("Single" if d <= -1.0 else "≈")
    if ci and s != "≈" and ci[0] <= 0 <= ci[1]:
        s += " (CI∋0)"
    return s


def lead_share(m, s):
    return "≈" if abs(m - s) <= 1 else ("Multi" if m > s else "Single")


def lead_time(tS, tM):
    if tS is None or tM is None:
        return "n/a"
    # one snapshot interval = 5 min; snapshots are logged 0.0-0.1 min after the tick, so a one-interval gap can read 4.9x min.
    # (Implementation fix made after the first run printed 20.0 / 15.0 as '≈'; the rule's meaning, one snapshot, is unchanged.)
    return "≈" if abs(tS - tM) < 4.9 else ("Multi" if tM < tS else "Single")


def compute(D):
    tasks = sorted(D)
    R = {"n_tasks": len(tasks)}
    def per(fn):
        S_ = [task_val(D[t]["Single"], fn) for t in tasks]; M_ = [task_val(D[t]["Same"], fn) for t in tasks]
        return S_, M_
    for T in TIMES:
        S_, M_ = per(lambda p, T=T: at(p, T + 1, 0))
        diffs = [m - s for s, m in zip(S_, M_)]
        ci = boot(diffs)
        R[f"A_mean_{T}"] = (mean(S_), mean(M_), ci)
        R[f"B_median_{T}"] = (median(S_), median(M_))
        R[f"C_share_{T}"] = (sum(m > s for s, m in zip(S_, M_)), sum(s > m for s, m in zip(S_, M_)), len(tasks))
    for f in FRACS:
        S_, M_ = per(lambda p, f=f: reach_own(p, f))
        R[f"D_reach{int(f * 100)}"] = (median(S_), median(M_))
    for W in (30, 60):
        S_, M_ = per(lambda p, W=W: auc(p, W))
        R[f"E_auc{W}"] = (mean(S_), mean(M_), boot([m - s for s, m in zip(S_, M_)]))
    for x in COSTS:
        S_, M_ = per(lambda p, x=x: at(p, x, 2))
        R[f"F_mean_${x}"] = (mean(S_), mean(M_), boot([m - s for s, m in zip(S_, M_)]))
        R[f"F_median_${x}"] = (median(S_), median(M_))
        R[f"F_share_${x}"] = (sum(m > s for s, m in zip(S_, M_)), sum(s > m for s, m in zip(S_, M_)), len(tasks))
    # R: mean curve reaches 80% of Single's mean final (1-min grid)
    target = 0.8 * mean([task_val(D[t]["Single"], lambda p: p[-1][1]) for t in tasks])
    def first(setup):
        for x in range(0, 241):
            if mean([task_val(D[t][setup], lambda p: at(p, x, 0)) for t in tasks]) >= target - 1e-9:
                return float(x)
        return None
    R["R_reach80_meancurve"] = (first("Single"), first("Same"))
    R["final"] = (mean([task_val(D[t]["Single"], lambda p: p[-1][1]) for t in tasks]), mean([task_val(D[t]["Same"], lambda p: p[-1][1]) for t in tasks]))
    return R


# ---------------------------------------------------------------- run
COMP = [("PB-5.6-r2", "PB GPT-5.6 run 2"), ("PB-5.6-r1", "PB GPT-5.6 run 1"), ("PB-6", "PB GPT-6"), ("PB-6.1", "PB GPT-6.1"), ("NL2-xhigh", "NL2Repo GPT-5.6 (xhigh Multi)")]
md = ["# Early-lead measures, Single vs Multi (Same Subagent) (earlylead_20261103_v1.py)", "",
      "Basis: 11-03 11:34, no queue-v4 reruns.", "", "## Measures and lead rules (fixed before computing)", ""]
md += [f"- {m}" for m in MEASURES] + [""] + [f"- {r}" for r in RULES] + [""]
print("\n".join(md)); sys.stdout.flush()

data = pb_sets(); data["NL2-xhigh"] = nl2_set()
RES = {k: compute(data[k]) for k, _ in COMP}
# Sensitivity (not part of the 5-comparison summary): drop the tasks whose GPT-5.6 Multi (Same) run fails queue rule v4 and is being
# rerun (docs/STATUS_QUEUE_V4_RERUNS_20261103-1150_v1.md; chosen by queue delay only, no score looked at). Both arms of the task go.
V4 = {"PB-5.6-r2": {"oha", "nnn", "errcheck", "figlet", "cppcheck", "curlie", "typst", "rumdl"},
      "PB-5.6-r1": {"jp2a", "errcheck", "figlet", "hush", "rumdl"}}
SENS = [(f"{g}-v4clean", f"{lab} without v4-rerun tasks") for g, lab in (("PB-5.6-r2", "PB GPT-5.6 run 2"), ("PB-5.6-r1", "PB GPT-5.6 run 1"))]
for g in V4:
    data[f"{g}-v4clean"] = {t: v for t, v in data[g].items() if t not in V4[g]}
    RES[f"{g}-v4clean"] = compute(data[f"{g}-v4clean"])

rows = []   # (measure label, key, kind)
for T in TIMES: rows.append((f"A mean @ {T} min", f"A_mean_{T}", "score"))
for T in TIMES: rows.append((f"B median @ {T} min", f"B_median_{T}", "score"))
for T in TIMES: rows.append((f"C share M>S @ {T} min", f"C_share_{T}", "share"))
for f in FRACS: rows.append((f"D median time to {int(f * 100)}% own final", f"D_reach{int(f * 100)}", "time"))
for W in (30, 60): rows.append((f"E time-avg score 0–{W} min", f"E_auc{W}", "score"))
for x in COSTS: rows.append((f"F mean @ ${x}", f"F_mean_${x}", "score"))
for x in COSTS: rows.append((f"F median @ ${x}", f"F_median_${x}", "score"))
for x in COSTS: rows.append((f"F share M>S @ ${x}", f"F_share_${x}", "share"))
rows.append(("R mean curve to 80% of Single's mean final (paper)", "R_reach80_meancurve", "time"))
rows.append(("(final score, context)", "final", "score"))

def cell(v, kind):
    if kind == "share":
        m, s, n = v
        return f"{m}/{s} of {n}", lead_share(m, s)
    if kind == "time":
        a, b = v
        f = lambda x: "–" if x is None else f"{x:.1f}"
        return f"{f(a)} / {f(b)}", lead_time(a, b)
    a, b = v[0], v[1]; ci = v[2] if len(v) > 2 else None
    d = b - a
    s = f"{a:.1f} / {b:.1f} ({d:+.1f}" + (f"; CI {ci[0]:+.1f}..{ci[1]:+.1f}" if ci else "") + ")"
    return s, lead_score(d, ci)

md += ["## All measures × all comparisons", "",
       "Cells: Single / Multi (difference; 95% CI of the mean difference) → leader. Shares: tasks Multi > Single / Single > Multi of n. "
       "Times in minutes (Single / Multi).", "",
       "| measure | " + " | ".join(f"{lab} (n={RES[k]['n_tasks']})" for k, lab in COMP) + " | summary |",
       "|---|" + "---|" * (len(COMP) + 1)]
summary = {}
for lab, key, kind in rows:
    cs = [cell(RES[k][key], kind) for k, _ in COMP]
    leaders = [c[1].split(" ")[0] for c in cs]
    if key == "final":
        sm = ""
    elif all(l == "Multi" for l in leaders):
        sm = "Multi in all 5"
    elif all(l == "Single" for l in leaders):
        sm = "Single in all 5"
    else:
        sm = ", ".join(f"{n} {sum(l == n for l in leaders)}" for n in ("Multi", "Single", "≈", "n/a") if sum(l == n for l in leaders))
    summary[lab] = dict(leaders=dict(zip([k for k, _ in COMP], [c[1] for c in cs])), summary=sm)
    md.append(f"| {lab} | " + " | ".join(f"{c[0]} → **{c[1]}**" for c in cs) + f" | {sm} |")
md += ["", "## Leader grid (compact)", "", "| measure | " + " | ".join(lab for _, lab in COMP) + " |", "|---|" + "---|" * len(COMP)]
for lab, key, kind in rows:
    if key == "final":
        continue
    md.append(f"| {lab} | " + " | ".join(summary[lab]["leaders"][k] for k, _ in COMP) + " |")
md += ["", "## Sensitivity: GPT-5.6 without the tasks whose Multi run is being rerun under queue rule v4", "",
       "Run 2 drops oha nnn errcheck figlet cppcheck curlie typst rumdl (8; rumdl's Multi run also lost its 10–30 min snapshots, so its "
       "score is held at 2.7 until minute 35); run 1 drops jp2a errcheck figlet rumdl (hush is already out).", "",
       "| measure | " + " | ".join(f"{lab} (n={RES[k]['n_tasks']})" for k, lab in SENS) + " |", "|---|" + "---|" * len(SENS)]
for lab, key, kind in rows:
    md.append(f"| {lab} | " + " | ".join("{} → **{}**".format(*cell(RES[k][key], kind)) for k, _ in SENS) + " |")
(HERE / "out_earlylead_20261103_v1.md").write_text("\n".join(md) + "\n")
(HERE / "out_earlylead_20261103_v1.json").write_text(json.dumps(dict(measures=MEASURES, rules=RULES, results=RES, summary=summary), indent=1, default=str))
print("\n".join(md[md.index("## All measures × all comparisons"):]))
