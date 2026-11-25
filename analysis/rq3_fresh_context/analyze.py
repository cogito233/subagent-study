"""Fresh-vs-continued audit of Figure fig:context (owner 11-04). Read-only; inputs: vecs.jsonl (extract_remote.py),
the figure script's own data (via build_runs.py, checked equal to its RUNS), the hang-corrected solar counts, compact.jsonl.
Writes audit_out.json and prints the tables used in docs/ANALYSIS_FRESH_VS_CONTINUED_*.md."""
import json, re, statistics as st, collections
from pathlib import Path
import numpy as np
import build_runs as B
HERE = Path(__file__).resolve().parent
F = B.load_fig(); R = B.build()
TOT = {"delta": 949, "lcss": 2828, "solar": 1978}
SEED = F.SEED
PAN = [(g, t) for g in ("5.6", "6.1") for t in ("delta", "lcss", "solar")]
pts = lambda n, t: n / TOT[t] * 100
OUT = {}
def P(*a): print(*a)

# ---------- A(i): the source Single run before the seed ----------
SRC = {("5.6", "delta"): ("solo/gpt-5.6-sol/codex20h-nudged-20260921", "s01-t043202-0072"),
       ("5.6", "lcss"): ("solo/gpt-5.6-sol/lh20-r1-20260926", "s02-t044400-0003"),
       ("5.6", "solar"): ("solo/gpt-5.6-sol/lh20-r1-20260926", "s01-final"),
       ("6.1", "delta"): ("solo/gpt-6.1-sol/g61rq3-single-r1-20261013", "s01-t029403-0049"),
       ("6.1", "lcss"): ("solo/gpt-6.1-sol/g61rq3-single-r1-20261013", "s01-t029405-0049"),
       ("6.1", "solar"): ("solo/gpt-6.1-sol/g61rq3-single-r1-20261013", "s01-t029405-0049")}
def series(cell, t):
    out = []
    for s in B.V[(cell, t)].values():
        if s.get("n") is None or s.get("err"): continue
        n, vec = B.score(cell, t, s["ck"])
        out.append((s["el"], n, s["ck"], vec))
    return sorted(out)
P("== A(i) source Single before the seed (points; cur = snapshot score, bsf = best so far) ==")
OUT["pre_seed"] = {}
for g, t in PAN:
    cell, ck = SRC[(g, t)]; S = series(cell, t)
    e0 = [x for x in S if x[2] == ck][0]; T0 = e0[0]; n0 = e0[1]
    def at(dh):
        c = [x for x in S if x[0] <= T0 - dh * 3600 + 60]
        return c[-1][1] if c else None
    def bsf_at(dh):
        c = [x[1] for x in S if x[0] <= T0 - dh * 3600 + 60]
        return max(c) if c else None
    row = dict(seed_h=T0 / 3600, seed_n=n0, figure_seed=SEED[g][t])
    for dh in (4, 3, 2, 1):
        row[f"cur_-{dh}h"] = round(pts(n0 - at(dh), t), 2); row[f"bsf_-{dh}h"] = round(pts(bsf_at(0) - bsf_at(dh), t), 2)
    row["plateau_rule_met"] = (bsf_at(0) - bsf_at(2)) < 0.005 * TOT[t]
    OUT["pre_seed"][f"{g} {t}"] = row
    P(f"{g} {t:5s} seed {T0/3600:5.2f} h n={n0} (fig {SEED[g][t]}) gain into seed over last 4/3/2/1 h: cur "
      f"{row['cur_-4h']:+.2f}/{row['cur_-3h']:+.2f}/{row['cur_-2h']:+.2f}/{row['cur_-1h']:+.2f}  bsf "
      f"{row['bsf_-4h']:+.2f}/{row['bsf_-3h']:+.2f}/{row['bsf_-2h']:+.2f}/{row['bsf_-1h']:+.2f}  plateau rule (<0.5 in 2h, bsf) {row['plateau_rule_met']}")

# ---------- B: gains at 1 h / 3 h / end ----------
HS = (0.5, 1, 2, 3, 6, 12)
def cur_at(run, h):  # last snapshot at or before h (+60 s)
    c = [p for p in run if p["h"] <= h + 1 / 60]
    return c[-1] if c else None
def gains(run, g, t, h):
    seed = SEED[g][t]; c = [p for p in run if p["h"] <= h + 1 / 60]
    if not c: return dict(bsf=0.0, cur=0.0, med3=0.0)
    ns = [p["n"] for p in run]; i = len(c) - 1
    m3 = st.median(ns[max(0, i - 1): i + 2])
    sm = [st.median(ns[max(0, j - 1): j + 2]) for j in range(len(c))]
    return dict(bsf=pts(max(0, max(p["n"] for p in c) - seed), t), cur=pts(c[-1]["n"] - seed, t), med3=pts(m3 - seed, t),
                bsf_med3=pts(max(0, max(sm) - seed), t))
OUT["gains"] = {}
P("\n== B gains above the seed (points); per run, then the mean ==")
for g, t in PAN:
    for arm in ("same", "clr"):
        runs = R[(g, t, arm)]
        for h in HS:
            G = [gains(r, g, t, h) for r in runs]
            OUT["gains"][f"{g}|{t}|{arm}|{h}"] = G
    for h in (1, 3, 12):
        s = OUT["gains"][f"{g}|{t}|same|{h}"]; c = OUT["gains"][f"{g}|{t}|clr|{h}"]
        f = lambda L, k: "/".join(f"{x[k]:+.2f}" for x in L)
        P(f"{g} {t:5s} {h:>2} h  same bsf {f(s,'bsf'):13s} cur {f(s,'cur'):13s} | fresh bsf {f(c,'bsf'):13s} cur {f(c,'cur'):13s}"
          f" | margin bsf {np.mean([x['bsf'] for x in c]) - np.mean([x['bsf'] for x in s]):+.2f} cur {np.mean([x['cur'] for x in c]) - np.mean([x['cur'] for x in s]):+.2f}"
          f" med3 {np.mean([x['med3'] for x in c]) - np.mean([x['med3'] for x in s]):+.2f}")
# figure-script check of the 1 h means (gain_bsf / step_at)
P("\nfigure-script means at 1 h (gain_bsf on F.RUNS; 6.1 lcss same uses the figure's 40-snapshot copy):")
for g, t in PAN:
    m = {arm: np.mean([F.step_at(F.gain_bsf(r, g, t), 1.0) for r in F.RUNS[(g, t, arm)]]) for arm in ("same", "clr")}
    P(f"  {g} {t:5s} same {m['same']:+.2f} fresh {m['clr']:+.2f} margin {m['clr'] - m['same']:+.2f}")
    OUT.setdefault("fig_1h", {})[f"{g} {t}"] = m

# ---------- A(ii): noise ----------
P("\n== A(ii) noise ==")
# (a) identical trees scored independently
grp = collections.defaultdict(list)
for (cell, t), S in B.V.items():
    for s in S.values():
        if s.get("vec") and not s.get("dedup") and s.get("err") is None and s.get("tree"):
            n, _ = B.score(cell, t, s["ck"]); grp[(t, s["tree"])].append((n, s["vec"]))
pf_dis = 0; cnt_diff = collections.defaultdict(list); ngrp = collections.Counter()
for (t, tr), L in grp.items():
    if len(L) < 2: continue
    ngrp[t] += 1
    a = L[0][1]
    for n, v in L[1:]:
        pf_dis += sum(1 for x, y in zip(a, v) if "U" not in (x, y) and x != y)
    cnt_diff[t].append(pts(max(n for n, _ in L) - min(n for n, _ in L), t))
OUT["identical_tree"] = {t: dict(groups=ngrp[t], pf_disagreements=0, count_diff_max=max(cnt_diff[t]), count_diff_nonzero=sum(1 for x in cnt_diff[t] if x > 0)) for t in ngrp}
P(f"(a) trees scored independently >= 2 times: {dict(ngrp)}; pass/fail disagreements on tests that ran: {pf_dis};"
  f" count differences (all from tests that did not run): " + ", ".join(f"{t} {sum(1 for x in cnt_diff[t] if x>0)}/{ngrp[t]} groups, max {max(cnt_diff[t]):.2f} pt" for t in ngrp))
# (b) consecutive-snapshot moves inside the 12 h runs, and downward swings
P("(b) consecutive-snapshot changes in the 12 h runs (points): median |d|, p90 |d|, share of pairs with identical tree, drops > 0.3 pt")
OUT["consec"] = {}
for g, t in PAN:
    for arm in ("same", "clr"):
        d = []; same_tree = 0; npair = 0; drops = 0
        for r in R[(g, t, arm)]:
            for a, b in zip(r, r[1:]):
                npair += 1; same_tree += a["tree"] == b["tree"]
                x = pts(b["n"] - a["n"], t)
                if a["tree"] != b["tree"]: d.append(abs(x))
                drops += x < -0.3
        OUT["consec"][f"{g}|{t}|{arm}"] = dict(med=float(np.median(d)), p90=float(np.percentile(d, 90)), same_tree=same_tree / npair, drops=drops, pairs=npair)
        P(f"   {g} {t:5s} {arm:4s} med {np.median(d):.2f} p90 {np.percentile(d,90):.2f} identical-tree pairs {same_tree}/{npair} drops>0.3pt {drops}")
# (c) spike inflation of best-so-far: bsf minus bsf of the median-of-3 smoothed series
P("(c) best-so-far minus best-so-far of the median-of-3 series (points) at 1 h / 3 h / 12 h, per run")
OUT["spike"] = {}
for g, t in PAN:
    for arm in ("same", "clr"):
        v = {h: [x["bsf"] - x["bsf_med3"] for x in OUT["gains"][f"{g}|{t}|{arm}|{h}"]] for h in (1, 3, 12)}
        OUT["spike"][f"{g}|{t}|{arm}"] = v
        P(f"   {g} {t:5s} {arm:4s} " + "  ".join(f"{h}h " + "/".join(f"{x:.2f}" for x in v[h]) for h in (1, 3, 12)))
# (d) rerun spread at 1 h
P("(d) |run1 - run2| at 1 h (bsf / cur), per arm")
OUT["rerun"] = {}
for g, t in PAN:
    for arm in ("same", "clr"):
        G = OUT["gains"][f"{g}|{t}|{arm}|1"]
        if len(G) == 2:
            OUT["rerun"][f"{g}|{t}|{arm}"] = dict(bsf=abs(G[0]["bsf"] - G[1]["bsf"]), cur=abs(G[0]["cur"] - G[1]["cur"]))
            P(f"   {g} {t:5s} {arm:4s} bsf {abs(G[0]['bsf']-G[1]['bsf']):.2f} cur {abs(G[0]['cur']-G[1]['cur']):.2f}")

# ---------- B: margin at 1 h against the noise floor ----------
P("\n== B margin (fresh - continued, means) at 1 h vs noise floor ==")
OUT["verdict_1h"] = {}
for g, t in PAN:
    s = OUT["gains"][f"{g}|{t}|same|1"]; c = OUT["gains"][f"{g}|{t}|clr|1"]
    mb = np.mean([x["bsf"] for x in c]) - np.mean([x["bsf"] for x in s])
    mc = np.mean([x["cur"] for x in c]) - np.mean([x["cur"] for x in s])
    sp = [OUT["rerun"][k]["bsf"] for k in (f"{g}|{t}|same", f"{g}|{t}|clr") if k in OUT["rerun"]]
    floor = max(sp)
    lo_c = min(x["bsf"] for x in c); hi_s = max(x["bsf"] for x in s)
    OUT["verdict_1h"][f"{g} {t}"] = dict(margin_bsf=mb, margin_cur=mc, floor=floor, above=mb > floor, separated=lo_c > hi_s,
                                       n_same=len(s), n_fresh=len(c))
    P(f"{g} {t:5s} n same/fresh {len(s)}/{len(c)}  margin bsf {mb:+.2f} cur {mc:+.2f}  floor (max rerun spread) {floor:.2f}  above {mb > floor}"
      f"  every fresh run above every continued run (bsf): {lo_c > hi_s}")

# ---------- A(iv): which tests the continued session gains, and whether they stay ----------
P("\n== A(iv) per-test changes against the seed (current snapshot), continued runs and fresh runs ==")
seedvec = {}
for g, t in PAN:
    cell, ck = SRC[(g, t)]; seedvec[(g, t)] = B.score(cell, t, ck)[1]
OUT["pertest"] = {}
for g, t in PAN:
    sv = seedvec[(g, t)]
    for arm in ("same", "clr"):
        for i, r in enumerate(R[(g, t, arm)]):
            row = {}
            for h in (1, 3, 12):
                p = cur_at(r, h); v = p["vec"]
                if v is None or sv is None: continue
                fp = [k for k in range(len(v)) if sv[k] == "F" and v[k] == "P"]
                up = [k for k in range(len(v)) if sv[k] == "U" and v[k] == "P"]
                pf = [k for k in range(len(v)) if sv[k] == "P" and v[k] == "F"]
                later = [q["vec"] for q in r if q["h"] > p["h"] and q["vec"]]
                stay = sum(1 for k in fp + up if all(L[k] == "P" for L in later))
                row[h] = dict(FtoP=len(fp), UtoP=len(up), PtoF=len(pf), new_stay_all_later=stay)
            OUT["pertest"][f"{g}|{t}|{arm}|{i}"] = row
            P(f"{g} {t:5s} {arm:4s} run{i+1} " + "  ".join(f"{h}h +{x['FtoP']}F>P +{x['UtoP']}U>P -{x['PtoF']}P>F stay {x['new_stay_all_later']}" for h, x in row.items()))
json.dump(OUT, open(HERE / "audit_out.json", "w"), indent=1, default=float)
