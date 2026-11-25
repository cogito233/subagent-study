"""Compaction event study for fig:context (continued sessions) and the original long Single-Extended runs.
Inputs: extract.jsonl (remote_extract.py on exechost: per checkpoint capture time, elapsed, n_passed, per-test passed set
by the evaluator's rule; 'compacted' timestamps of the latest captured rollouts) and the v10 figure module's RUNS (the
exact score series the figure draws, hang-corrected for solar)."""
import json, math, random, sys, importlib.util, datetime as dt
from pathlib import Path
import numpy as np

H = Path(__file__).resolve().parent
ROOT = Path("<REPO>")
spec = importlib.util.spec_from_file_location("v10", ROOT / "paper/merged-v2-zh/figures/src/make_rq3_context_20261023_v10.py")
V = importlib.util.module_from_spec(spec); sys.argv = ["x"]; spec.loader.exec_module(V)
ep = lambda s: dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
E = {}
for l in open(H / "extract.jsonl"):
    if l.startswith("{"):
        d = json.loads(l); d["allrows"] = d["rows"]; d["rows"] = [r for r in d["rows"] if "-t" in r["cid"]]; E[(d["cell"].split("/")[-1], d["inst"].split("__")[1].split(".")[0])] = d
TK = {"delta": "delta", "lightningcss": "lcss", "solar": "solar"}
SEG = 3 * 3600
elof = lambda cid: int(cid.split("-t")[1].split("-")[0])


def fig_sessions():
    """-> list of dict(name, gen, task, pts=[(x, n, passed_set or None)], comp=[x], end, step_bounds)."""
    out = []
    for gen in ("5.6", "6.1"):
        for t in ("delta", "lcss", "solar"):
            runs = V.RUNS[(gen, t, "same")]
            for i, run in enumerate(runs):
                tname = {"delta": "delta", "lcss": "lightningcss", "solar": "solar"}[t]
                if gen == "5.6":
                    key = (f"s1-{t}-r{i+1}-20261014", tname)
                    d = E[key]; rows = [r for r in d["rows"] if r["cid"][:3] in ("s02", "s03", "s04", "s05")]
                    t0 = {k: min(elof(r["cid"]) for r in rows if r["cid"].startswith(f"s0{k}")) for k in (2, 3, 4, 5)}
                    xof = lambda r: ((int(r["cid"][2]) - 2) * SEG + elof(r["cid"]) - t0[int(r["cid"][2])]) / 3600
                    bounds = [3.0, 6.0, 9.0]
                    # the seed: lightningcss's source run had its own step 2, so the s02 rows up to the seed (s02-t044400-0003)
                    # are copies of the source run (captured 09-26) and sit at x = 0.17-0.5 h in the v10 figure frame
                    seed_el = {"delta": 43202, "lcss": 44400, "solar": 35408}[t]
                    seed_x = max(0.0, (seed_el - t0[2]) / 3600)
                    rows_all = rows
                    rows = [r for r in rows if not (r["cid"].startswith("s02") and elof(r["cid"]) <= seed_el)]
                elif t == "lcss":
                    seed_x = 0.0
                    key = ("s1g61-lcss-r2-20261018", tname); d = E[key]
                    T0 = [r for r in d["rows"] if r["cid"] == "s01-t029405-0049"][0]["el"]
                    rows = [r for r in d["allrows"] if r["cid"].startswith("s02-")]
                    xof = lambda r: (r["el"] - T0) / 3600
                    bounds = []
                else:
                    key = ("g61rq3-single-r1-20261013", tname); d = E[key]
                    seed = [r for r in d["rows"] if r["cid"].startswith("s01-") and r["cid"].endswith("-0049")][0]
                    T0 = elof(seed["cid"])
                    rows = [r for r in d["rows"] if r["cid"].startswith("s01-") and T0 < elof(r["cid"]) <= T0 + 4 * SEG + 60]
                    xof = lambda r: (elof(r["cid"]) - T0) / 3600
                    bounds = []
                    seed_x = 0.0
                cks = sorted(((xof(r), ep(r["at"]), r) for r in rows), key=lambda z: z[0])
                # attach per-test sets to the figure's points by x
                pts = []
                for x, n, _ in run:
                    if x <= seed_x + 1e-9:
                        continue  # pre-seed copy (GPT-5.6 lightningcss only)
                    j = min(range(len(cks)), key=lambda k: abs(cks[k][0] - x))
                    assert abs(cks[j][0] - x) < 0.02, (key, x, cks[j][0])
                    r = cks[j][2]
                    if t != "solar":
                        assert int(r["n"]) == n, (key, x, r["n"], n)
                    pts.append((x, n, set(r["p"]) if "p" in r else None))
                seedrow = [r for r in d["rows"] if r["cid"] == {"5.6": None}.get(gen, "")] if False else None
                # compactions -> figure x: last checkpoint captured at or before the compaction
                comp = []
                for c in d["comp"]:
                    tc = ep(c)
                    prev = [z for z in cks if z[1] <= tc]
                    if tc > cks[-1][1] + 900 or tc < cks[0][1] - 1200:
                        continue  # outside the continued session (pre-seed compactions of the source run, or after its end)
                    if not prev:  # between the switch and the first post-seed snapshot (about 10 min)
                        x = cks[0][0] - (cks[0][1] - tc) / 3600
                        if x < seed_x - 0.2 or (gen == "6.1" and x < 0):
                            continue
                        comp.append(max(x, seed_x)); continue
                    x0, a0, _ = prev[-1]
                    comp.append(x0 + (tc - a0) / 3600)
                seed_cid = {("5.6", "delta"): "s01-t043202-0072", ("5.6", "lcss"): "s02-t044400-0003",
                            ("5.6", "solar"): "s01-final"}.get((gen, t), "s01-t029405-0049" if t != "delta" else "s01-t029403-0049")
                seedp = set([r for r in d["allrows"] if r["cid"] == seed_cid][0]["p"])
                out.append(dict(name=f"{key[0]}|{key[1]}", gen=gen, task=t, pts=pts, comp=sorted(comp), seedp=seedp,
                                end=pts[-1][0], start=seed_x, bounds=bounds, seed=V.SEED[gen][t], tot=V.TOT[t]))
    return out


def long_sessions():
    """Original long Single-Extended runs from t = 0 (step 1 only; per-test raw scores)."""
    spec_ = [("codex20h-nudged-20260921", "delta", "5.6"), ("lh20-r1-20260926", "lightningcss", "5.6"),
             ("lh20-r1-20260926", "solar", "5.6"), ("g61rq3-single-r1-20261013", "delta", "6.1"),
             ("g61rq3-single-r1-20261013", "lightningcss", "6.1"), ("g61rq3-single-r1-20261013", "solar", "6.1")]
    out = []
    for cell, tname, gen in spec_:
        d = E[(cell, tname)]
        rows = [r for r in d["rows"] if r["cid"].startswith("s01-") and r.get("n") is not None and r.get("N")
                and "p" in r and elof(r["cid"]) > 0]
        allck = sorted(((elof(r["cid"]) / 3600, ep(r["at"])) for r in d["rows"] if r["cid"].startswith("s01-")
                        and r["cid"] != "s01-final"))
        pts = sorted((elof(r["cid"]) / 3600, int(r["n"]), set(r["p"])) for r in rows)
        comp = []
        for c in d["comp"]:
            tc = ep(c)
            prev = [z for z in allck if z[1] <= tc]
            if not prev or tc > allck[-1][1] + 900:
                continue
            comp.append(prev[-1][0] + (tc - prev[-1][1]) / 3600)
        t = TK[tname]
        out.append(dict(name=f"{cell}|{tname} (full run)", gen=gen, task=t, pts=pts, comp=sorted(comp), end=pts[-1][0],
                        start=pts[0][0], bounds=[], seed=None, tot=V.TOT[t], seedp=set()))
    return out


def S(s, x, kind):
    """score in points at time x: current snapshot (last point <= x) or best so far (incl. the seed)."""
    best = s["seed"] if s["seed"] is not None else -1e9
    cur = s["seed"]
    for px, n, _ in s["pts"]:
        if px > x + 1e-9:
            break
        cur = n; best = max(best, n)
    v = cur if kind == "cur" else best
    return v / s["tot"] * 100


def S3(s, x):
    """de-glitched current score: median of the last three snapshot scores <= x (the seed counts as a snapshot)."""
    v = [s["seed"]] if s["seed"] is not None else []
    for px, n, _ in s["pts"]:
        if px > x + 1e-9:
            break
        v.append(n)
    return float(np.median(v[-3:])) / s["tot"] * 100


def U(s, x):
    """number of tests passed at least once since the seed (or run start), up to x."""
    u = set(s["seedp"])
    for px, _, p in s["pts"]:
        if px > x + 1e-9:
            break
        if p is not None:
            u |= p
    return len(u)


def P(s, x):
    cur = None
    for px, _, p in s["pts"]:
        if px > x + 1e-9:
            break
        if p is not None:
            cur = p
    return cur


def valid(s, t, w, rule, other):
    lo = s.get("start", 0.0)
    if t - w < lo - 1e-9 or t + w > s["end"] + 1e-9:
        return False
    if rule == "strict":  # no other compaction anywhere in [t-w, t+w]
        return not any(abs(c - t) <= w and abs(c - t) > 1e-9 for c in other)
    return not any(0 < c - t <= w for c in other)  # lenient: only the next compaction may not fall in the after-window


def measure(s, t, w):
    a = S(s, t + w, "cur") - S(s, t, "cur"); b = S(s, t, "cur") - S(s, t - w, "cur")
    ab = S(s, t + w, "bsf") - S(s, t, "bsf"); bb = S(s, t, "bsf") - S(s, t - w, "bsf")
    p0, p1, p2 = P(s, t - w), P(s, t), P(s, t + w)
    na = len(p2 - p1) if p1 is not None and p2 is not None else None
    nb = len(p1 - p0) if p0 is not None and p1 is not None else None
    c3a = S3(s, t + w) - S3(s, t); c3b = S3(s, t) - S3(s, t - w)
    fa = U(s, t + w) - U(s, t); fb = U(s, t) - U(s, t - w)
    return dict(cur=(a, b), bsf=(ab, bb), new=(na, nb), cur3=(c3a, c3b), first=(fa, fb))


def sign_p(k, n):
    if n == 0:
        return float("nan")
    tail = sum(math.comb(n, i) for i in range(0, min(k, n - k) + 1)) / 2 ** n
    return min(1.0, 2 * tail)


def perm_p(ds, it=20000, seed=0):
    ds = [d for d in ds if d is not None]
    if not ds:
        return float("nan")
    rng = random.Random(seed); obs = abs(np.mean(ds)); c = 0
    for _ in range(it):
        if abs(np.mean([d if rng.random() < .5 else -d for d in ds])) >= obs - 1e-12:
            c += 1
    return c / it


def summarize(ds):
    ds = [d for d in ds if d is not None]
    n = len(ds); pos = sum(d > 1e-9 for d in ds); neg = sum(d < -1e-9 for d in ds)
    if n == 0:
        return dict(n=0)
    return dict(n=n, mean=float(np.mean(ds)), median=float(np.median(ds)), pos=pos, neg=neg, tie=n - pos - neg,
                sign_p=sign_p(pos, pos + neg), perm_p=perm_p(ds))


def control_grid(s, w, rule, step=1 / 12, gap=0.25):
    """5-min grid times inside the run (window [x-w, x+w] inside the run) at least `gap` h from every compaction.
    Control windows may contain a compaction (at w = 1 h there would be almost none otherwise); they measure the general
    after-minus-before trend at ordinary times of the same sessions."""
    lo = s.get("start", 0.0)
    xs = np.arange(lo + w, s["end"] - w + 1e-9, step)
    return [x for x in xs if not any(abs(c - x) < gap for c in s["comp"])]


def placebo(sess, evs_by_sess, w, metric, it=5000, seed=1):
    """Draw, per session, as many control points as it has compaction events; pooled mean(after-before) distribution."""
    rng = random.Random(seed)
    grids = {s["name"]: control_grid(s, w, "strict") for s in sess}
    obs = []
    for s in sess:
        obs += [e[metric] for e in evs_by_sess[s["name"]]]
    obs = [o for o in obs if o is not None]
    cache = {}
    def m(s, x):
        k = (s["name"], round(x, 4))
        if k not in cache:
            r = measure(s, x, w)
            cache[k] = {"cur": r["cur"][0] - r["cur"][1], "bsf": r["bsf"][0] - r["bsf"][1],
                        "cur3": r["cur3"][0] - r["cur3"][1], "first": r["first"][0] - r["first"][1],
                        "new": None if None in r["new"] else r["new"][0] - r["new"][1]}
        return cache[k][metric]
    allc = [m(s, x) for s in sess for x in grids[s["name"]]]
    allc = [a for a in allc if a is not None]
    means = []
    for _ in range(it):
        v = []
        for s in sess:
            k = len(evs_by_sess[s["name"]]); g = grids[s["name"]]
            if k and g:
                v += [m(s, rng.choice(g)) for _ in range(k)]
        v = [a for a in v if a is not None]
        means.append(np.mean(v) if v else np.nan)
    means = np.array(means)
    om = float(np.mean(obs)) if obs else float("nan")
    return dict(obs_mean=om, ctrl_mean=float(np.mean(allc)) if allc else float("nan"),
                ctrl_median=float(np.median(allc)) if allc else float("nan"),
                ctrl_pos=sum(a > 1e-9 for a in allc), ctrl_neg=sum(a < -1e-9 for a in allc), ctrl_n=len(allc),
                p_ge=float(np.mean(means >= om - 1e-12)), p_two=float(2 * min(np.mean(means >= om - 1e-12), np.mean(means <= om + 1e-12))))


def run(sess, label, rules=("strict", "lenient"), ws=(0.5, 1.0)):
    res = {"label": label, "sessions": [], "pooled": {}}
    for s in sess:
        res["sessions"].append(dict(name=s["name"], gen=s["gen"], task=s["task"], end=round(s["end"], 2),
                                    comp=[round(c, 2) for c in s["comp"]], n_comp=len(s["comp"])))
    for rule in rules:
        for w in ws:
            evs = {}
            for s in sess:
                evs[s["name"]] = []
                for c in s["comp"]:
                    if valid(s, c, w, rule, s["comp"]):
                        r = measure(s, c, w)
                        evs[s["name"]].append(dict(t=c, cur_a=r["cur"][0], cur_b=r["cur"][1], bsf_a=r["bsf"][0],
                                                   bsf_b=r["bsf"][1], new_a=r["new"][0], new_b=r["new"][1],
                                                   cur=r["cur"][0] - r["cur"][1], bsf=r["bsf"][0] - r["bsf"][1],
                                                   new=None if None in r["new"] else r["new"][0] - r["new"][1],
                                                   cur3_a=r["cur3"][0], cur3_b=r["cur3"][1], cur3=r["cur3"][0] - r["cur3"][1],
                                                   first_a=r["first"][0], first_b=r["first"][1], first=r["first"][0] - r["first"][1],
                                                   cross_bound=any(c - w < b < c + w for b in s["bounds"])))
            for grp in ("5.6", "6.1", "all"):
                ss = [s for s in sess if grp == "all" or s["gen"] == grp]
                E_ = [e for s in ss for e in evs[s["name"]]]
                k = f"{rule}|w={w}|{grp}"
                res["pooled"][k] = dict(n_events=len(E_), n_comp=sum(len(s["comp"]) for s in ss))
                for metric in ("cur", "cur3", "bsf", "new", "first"):
                    res["pooled"][k][metric] = summarize([e[metric] for e in E_])
                    res["pooled"][k][metric]["after_mean"] = float(np.mean([e[metric + "_a"] for e in E_ if e[metric + "_a"] is not None and e[metric + "_b"] is not None])) if E_ else None
                    res["pooled"][k][metric]["before_mean"] = float(np.mean([e[metric + "_b"] for e in E_ if e[metric + "_a"] is not None and e[metric + "_b"] is not None])) if E_ else None
                    if rule == "strict":
                        res["pooled"][k][metric]["placebo"] = placebo(ss, {s["name"]: evs[s["name"]] for s in ss}, w, metric)
                if rule == "strict":  # sensitivity: drop windows that cross a 3 h resume prompt (GPT-5.6 steps)
                    E2 = [e for e in E_ if not e["cross_bound"]]
                    res["pooled"][k]["no_resume_cross"] = {m: summarize([e[m] for e in E2]) for m in ("cur", "cur3", "bsf", "first")}
                    res["pooled"][k]["no_resume_cross"]["n_events"] = len(E2)
                    for m in ("cur", "cur3", "bsf", "first"):
                        res["pooled"][k]["no_resume_cross"][m]["after_mean"] = float(np.mean([e[m + "_a"] for e in E2])) if E2 else None
                        res["pooled"][k]["no_resume_cross"][m]["before_mean"] = float(np.mean([e[m + "_b"] for e in E2])) if E2 else None
            if rule == "strict":
                for s in sess:
                    for e in evs[s["name"]]:
                        e["t"] = round(e["t"], 3)
                res.setdefault("events", {})[f"w={w}"] = evs
    return res


if __name__ == "__main__":
    F = fig_sessions(); L = long_sessions()
    for s in F + L:
        print(f"{s['name']:48s} gen {s['gen']} end {s['end']:.2f} h  comp {len(s['comp'])}: {[round(c, 2) for c in s['comp']]}")
    out = dict(fig=run(F, "fig:context continued sessions"), long=run(L, "original long Single-Extended runs"))
    json.dump(out, open(H / "event_study_out.json", "w"), indent=1, default=float)
    json.dump({s["name"]: dict(gen=s["gen"], task=s["task"], comp=s["comp"]) for s in F},
              open(H / "fig_compaction_x.json", "w"), indent=1)
    for part in ("fig", "long"):
        print("\n==", out[part]["label"])
        for k, v in out[part]["pooled"].items():
            line = f"{k:22s} events {v['n_events']:3d}/{v['n_comp']:3d}"
            for m in ("cur", "cur3", "bsf", "first"):
                x = v[m]
                if x.get("n"):
                    line += (f" | {m}: after {x['after_mean']:+.2f} before {x['before_mean']:+.2f} d mean {x['mean']:+.2f}"
                             f" med {x['median']:+.2f} {x['pos']}>{x['neg']}< sign p {x['sign_p']:.2f} perm p {x['perm_p']:.2f}")
                    if "placebo" in x:
                        pl = x["placebo"]
                        line += f" [ctrl d mean {pl['ctrl_mean']:+.2f} ({pl['ctrl_pos']}>{pl['ctrl_neg']}<, n={pl['ctrl_n']}) placebo p2 {pl['p_two']:.2f}]"
            print(line)
            if "no_resume_cross" in v and v["no_resume_cross"]["n_events"] != v["n_events"]:
                nr = v["no_resume_cross"]; line = f"   no 3h-resume crossing: events {nr['n_events']}"
                for m in ("bsf", "first", "cur3"):
                    x = nr[m]
                    if x.get("n"):
                        line += f" | {m}: after {x['after_mean']:+.2f} before {x['before_mean']:+.2f} med {x['median']:+.2f} {x['pos']}>{x['neg']}< sign p {x['sign_p']:.2f} perm p {x['perm_p']:.2f}"
                print(line)
