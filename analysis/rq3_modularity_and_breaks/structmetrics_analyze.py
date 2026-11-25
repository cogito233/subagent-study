#!/usr/bin/env python3
"""Structure metrics analysis (local, pure Python). Inputs: cells_metrics.jsonl, oracle_metrics.jsonl (from
metrics_remote.py on exechost), rq2x_finals_v3.csv (pending reasons). Outputs: per_run.csv, cell_means.csv, pairs.csv,
oracle.csv, summary.txt (all numbers quoted in README.md)."""
import csv, json, math, os, re, statistics as st, collections, random
HERE = os.path.dirname(os.path.abspath(__file__))
AN = os.path.dirname(HERE)
OUT = open(f"{HERE}/summary.txt", "w")
def say(*a):
    s = " ".join(str(x) for x in a); print(s); OUT.write(s + "\n")

# ---------------- load ----------------
cells = [json.loads(l) for l in open(f"{HERE}/cells_metrics.jsonl")]
orc = {}
for l in open(f"{HERE}/oracle_metrics.jsonl"):
    d = json.loads(l); orc[d["task"]] = d
pend = {}
for r in csv.DictReader(open(f"{AN}/rq2x_finals_20261019/rq2x_finals_v3.csv")):
    if r["status"] != "complete" and r["source"]:
        m = re.match(r"((?:solo|subagent-optional|speedmax)/[^ ]+?/instances/[^/]+)/", r["source"])
        if m: pend[m.group(1)] = r["note"]
P = "<RUNNER>/artifacts/programbench-codex/"

def score_of(c):
    """final score used for the score relation, and its source; None = excluded from score analysis."""
    rel = c["path"].replace(P, "")
    if c.get("score") is not None: return c["score"], c["score_src"]
    if rel in pend:
        note = pend[rel]; m = re.search(r"upper bound \+([\d.]+) pt", note)
        if m and float(m.group(1)) <= 2.0: return c.get("direct_score"), "direct (hang correction <= %s pt pending)" % m.group(1)
        return None, "excluded: " + note[:60]
    if c["gen"] == "6.1" and c["setup"] == "Multi" and c["task"] == "elfcat" and "g61k1-default" in rel:
        return 0.0, "owner rule 10-17: no compile.sh = 0"
    if c.get("direct_score") is None: return None, "no valid final eval"
    return c["direct_score"], "direct"

rows = []
for c in cells:
    if c.get("error") or c.get("died"): continue
    sc, src = score_of(c)
    loc = c.get("loc") or 0
    if c["task"] == "broot": sc, src = None, "broot excluded (as tab_xgen)"
    k = loc / 1000 if loc else None
    o = orc.get(c["task"])
    r = dict(gen=c["gen"], setup=c["setup"], task=c["task"], run=c["run"], sets="+".join(c["sets"]), score=sc, score_src=src,
             lang=c.get("lang"), n_files=c.get("n_files"), loc=loc, largest_share=c.get("largest_share"),
             single_file=int((c.get("largest_share") or 0) >= 0.9) if loc else None,
             files_per_kloc=round(c["n_files"] / k, 3) if k else None,
             loc_per_file=round(loc / c["n_files"], 1) if k and c.get("n_files") else None,
             n_func=c.get("n_func"), func_per_kloc=round(c["n_func"] / k, 2) if k else None,
             n_types=c.get("n_types"), types_per_kloc=round(c["n_types"] / k, 2) if k else None,
             ccn_mean=c.get("ccn_mean"), ccn_gt10=c.get("ccn_gt10"), ccn_gt20=c.get("ccn_gt20"), ccn_max=c.get("ccn_max"),
             fn_nloc_mean=c.get("fn_nloc_mean"), n_modules=c.get("n_modules"), n_edges=c.get("n_edges"),
             edges_per_module=round(c["n_edges"] / c["n_modules"], 3) if c.get("n_modules") else None,
             n_sub=c.get("n_sub"), tip=c.get("tip"), notes=";".join(x for x in ["t0_from_sibling" if c.get("t0_from_sibling") else "",
                 "dot_dir_fallback" if c.get("dot_dir_fallback") else "", ("gen_dropped=%d" % len(c["gen_dropped"])) if c.get("gen_dropped") else ""] if x),
             oracle_lang=o.get("lang") if o else None)
    # distance to oracle (normalised metrics; log ratios)
    if o and k and o.get("loc"):
        ofpk = o["n_files"] / (o["loc"] / 1000)
        def lr(a, b): return abs(math.log(a / b)) if a and b and a > 0 and b > 0 else None
        r["d_files_per_kloc"] = lr(r["files_per_kloc"], ofpk)
        r["d_largest_share"] = lr(r["largest_share"], o["largest_share"])
        r["d_ccn_mean"] = lr(r["ccn_mean"], o["ccn_mean"])
        r["d_fn_nloc"] = lr(r["fn_nloc_mean"], o["fn_nloc_mean"])
        ds = [r[x] for x in ("d_files_per_kloc", "d_largest_share", "d_ccn_mean", "d_fn_nloc")]
        r["d_oracle"] = round(sum(ds) / 4, 4) if all(x is not None for x in ds) else None
        for x in ("d_files_per_kloc", "d_largest_share", "d_ccn_mean", "d_fn_nloc"):
            r[x] = round(r[x], 4) if r[x] is not None else None
    rows.append(r)

valid = [r for r in rows if r["loc"]]
cols = list(dict.fromkeys(k for r in rows for k in r))
with open(f"{HERE}/per_run.csv", "w", newline="") as f:
    w = csv.DictWriter(f, cols); w.writeheader(); [w.writerow(r) for r in sorted(rows, key=lambda r: (r["gen"], r["task"], r["setup"], r["run"]))]
with open(f"{HERE}/oracle.csv", "w", newline="") as f:
    oc = ["task", "lang", "n_files", "loc", "loc_per_file", "n_func", "n_types", "files_per_kloc", "largest_share", "func_per_kloc", "types_per_kloc", "ccn_mean", "ccn_gt10", "ccn_gt20", "ccn_max", "fn_nloc_mean", "n_modules", "n_edges", "edges_per_module", "gen_dropped"]
    w = csv.DictWriter(f, oc); w.writeheader()
    for t, o in sorted(orc.items()):
        k = o["loc"] / 1000
        w.writerow(dict(task=t, lang=o["lang"], n_files=o["n_files"], loc=o["loc"], loc_per_file=round(o["loc"] / o["n_files"], 1), n_func=o["n_func"], n_types=o["n_types"], files_per_kloc=round(o["n_files"] / k, 3), largest_share=o["largest_share"],
                        func_per_kloc=round(o["n_func"] / k, 2), types_per_kloc=round(o["n_types"] / k, 2), ccn_mean=o["ccn_mean"], ccn_gt10=o["ccn_gt10"],
                        ccn_gt20=o["ccn_gt20"], ccn_max=o["ccn_max"], fn_nloc_mean=o["fn_nloc_mean"], n_modules=o["n_modules"], n_edges=o["n_edges"],
                        edges_per_module=round(o["n_edges"] / o["n_modules"], 3), gen_dropped=len(o.get("gen_dropped") or [])))

# ---------------- helpers ----------------
def med(x): x = [v for v in x if v is not None]; return st.median(x) if x else None
def q(x, p):
    x = sorted(v for v in x if v is not None)
    if not x: return None
    i = (len(x) - 1) * p; lo = int(i); hi = min(lo + 1, len(x) - 1); return x[lo] + (x[hi] - x[lo]) * (i - lo)
def rank(x):
    o = sorted(range(len(x)), key=lambda i: x[i]); r = [0] * len(x); i = 0
    while i < len(o):
        j = i
        while j + 1 < len(o) and x[o[j + 1]] == x[o[i]]: j += 1
        for k in range(i, j + 1): r[o[k]] = (i + j) / 2
        i = j + 1
    return r
def pearson(a, b):
    n = len(a)
    if n < 3: return None
    ma, mb = sum(a) / n, sum(b) / n
    sa = math.sqrt(sum((x - ma) ** 2 for x in a)); sb = math.sqrt(sum((y - mb) ** 2 for y in b))
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb) if sa and sb else None
def spearman(a, b):
    pr = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    if len(pr) < 4: return None, len(pr)
    return pearson(rank([p[0] for p in pr]), rank([p[1] for p in pr])), len(pr)
def perm_p(a, b, n=4000, seed=1):
    pr = [(x, y) for x, y in zip(a, b) if x is not None and y is not None]
    if len(pr) < 4: return None
    xs, ys = rank([p[0] for p in pr]), rank([p[1] for p in pr]); r0 = abs(pearson(xs, ys) or 0); rnd = random.Random(seed); c = 0
    for _ in range(n):
        ys2 = ys[:]; rnd.shuffle(ys2)
        if abs(pearson(xs, ys2) or 0) >= r0 - 1e-12: c += 1
    return (c + 1) / (n + 1)
def lg2(x): return math.log2(x) if x and x > 0 else None

# ---------------- cell means per (gen, task, setup) ----------------
MET = ["n_files", "loc", "loc_per_file", "n_func", "n_types", "largest_share", "single_file", "files_per_kloc", "func_per_kloc", "types_per_kloc", "ccn_mean", "ccn_gt10", "ccn_gt20", "ccn_max",
       "fn_nloc_mean", "edges_per_module", "d_oracle", "d_files_per_kloc", "d_largest_share", "d_ccn_mean", "d_fn_nloc"]
grp = collections.defaultdict(list)
for r in valid: grp[(r["gen"], r["task"], r["setup"])].append(r)
cm = {}
for k, rs in grp.items():
    m = {"n_runs": len(rs)}
    for x in MET:
        v = [r[x] for r in rs if r.get(x) is not None]
        m[x] = (2 ** (sum(math.log2(max(y, 1e-9)) for y in v) / len(v)) if x in ("n_files", "loc", "files_per_kloc") else sum(v) / len(v)) if v else None
    s = [r["score"] for r in rs if r["score"] is not None]
    m["score"] = sum(s) / len(s) if s else None; m["n_scored"] = len(s)
    cm[k] = m
with open(f"{HERE}/cell_means.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["gen", "task", "setup", "n_runs", "n_scored", "score"] + MET)
    for k in sorted(cm): w.writerow(list(k) + [cm[k]["n_runs"], cm[k]["n_scored"], round(cm[k]["score"], 3) if cm[k]["score"] is not None else ""] +
                                    [round(cm[k][x], 4) if cm[k][x] is not None else "" for x in MET])

HARD = {"atlas", "gittype", "skeema", "gomplate", "ffmpeg", "php-src"}
RQ3T = {"delta", "lightningcss", "solar"}
def tset(task): return "hard" if task in HARD else "random"
GENS = ["5.6", "6", "6.1"]

# ---------------- coverage ----------------
say("=== Coverage (cells with product code) ===")
cov = collections.Counter((r["gen"], r["setup"]) for r in valid)
for g in GENS:
    say(g, {s: cov[(g, s)] for s in ["Single", "Single-Probe", "Single-Extended", "Multi", "Single-Extended-long", "Multi-Extended"] if cov[(g, s)]})
say("cells without product code:", [(r["gen"], r["setup"], r["task"], r["run"]) for r in rows if not r["loc"]])
say("cells excluded from score analysis:", collections.Counter(r["score_src"].split(":")[0] for r in valid if r["score"] is None))

# ---------------- per generation x setup summary (task-level cell means; natural-stop sets) ----------------
def summ(keys, label):
    ms = [cm[k] for k in keys if k in cm]
    if not ms: return None
    return dict(label=label, n_tasks=len(ms),
                files=med([m["n_files"] for m in ms]), files_q=(q([m["n_files"] for m in ms], .25), q([m["n_files"] for m in ms], .75)),
                single=sum(1 for m in ms if m["single_file"] is not None and m["single_file"] >= 0.5), largest=med([m["largest_share"] for m in ms]),
                loc=med([m["loc"] for m in ms]), fpk=med([m["files_per_kloc"] for m in ms]), tpk=med([m["types_per_kloc"] for m in ms]),
                ccn=med([m["ccn_mean"] for m in ms]), gt10=med([m["ccn_gt10"] for m in ms]), gt20=med([m["ccn_gt20"] for m in ms]),
                fnl=med([m["fn_nloc_mean"] for m in ms]), epm=med([m["edges_per_module"] for m in ms]), dor=med([m["d_oracle"] for m in ms]),
                score=med([m["score"] for m in ms]))
say("\n=== Per generation x setup: median over tasks of the task-level cell mean (natural-stop sets, broot excluded) ===")
say("single = tasks whose cell is single-file (largest file >= 90% of LOC, majority of runs)")
TAB = {}
for setname, tasks in [("all", None), ("random", "random"), ("hard", "hard")]:
    for g in GENS:
        for s in ["Single", "Single-Probe", "Single-Extended", "Multi"]:
            keys = [k for k in cm if k[0] == g and k[2] == s and k[1] != "broot" and (tasks is None or tset(k[1]) == tasks)]
            x = summ(keys, f"{setname} {g} {s}")
            if x:
                TAB[(setname, g, s)] = x
                say(f"{setname:6s} {g:4s} {s:16s} n={x['n_tasks']:2d} files={x['files']:.1f} [{x['files_q'][0]:.1f}-{x['files_q'][1]:.1f}] single={x['single']}/{x['n_tasks']} largest={x['largest']:.2f} "
                    f"LOC={x['loc']:.0f} files/kLOC={x['fpk']:.2f} types/kLOC={x['tpk']:.1f} CCN={x['ccn']:.2f} >10={x['gt10']:.3f} >20={x['gt20']:.3f} fnLOC={x['fnl']:.1f} "
                    f"edges/mod={x['epm'] if x['epm'] is None else round(x['epm'],2)} d_oracle={x['dor'] if x['dor'] is None else round(x['dor'],2)} score={x['score'] if x['score'] is None else round(x['score'],1)}")
# RQ3 long runs
say("\n=== RQ3 long runs (one task-level cell per setup) ===")
for g in ["5.6", "6.1"]:
    for t in sorted(RQ3T):
        for s in ["Single-Extended-long", "Multi-Extended"]:
            m = cm.get((g, t, s))
            if m: say(f"{g} {t:12s} {s:21s} runs={m['n_runs']} files={m['n_files']:.1f} largest={m['largest_share']:.2f} LOC={m['loc']:.0f} files/kLOC={m['files_per_kloc']:.2f} "
                      f"CCN={m['ccn_mean']:.2f} >10={m['ccn_gt10']:.3f} fnLOC={m['fn_nloc_mean']:.1f} d_oracle={m['d_oracle']:.2f} score={m['score']}")
say("\nRQ3 per-run:")
for r in sorted([r for r in valid if "rq3" in r["sets"]], key=lambda r: (r["gen"], r["task"], r["setup"])):
    say(f"  {r['gen']} {r['task']:12s} {r['setup']:21s} {r['run'].split('/')[-1]:32s} files={r['n_files']} largest={r['largest_share']} LOC={r['loc']} CCN={r['ccn_mean']} >10={r['ccn_gt10']} score={r['score']}")

# ---------------- oracle ----------------
say("\n=== Oracle (upstream program, product scope) ===")
for t, o in sorted(orc.items()):
    say(f"  {t:12s} {o['lang']:3s} files={o['n_files']} LOC={o['loc']} files/kLOC={o['n_files']/(o['loc']/1000):.2f} largest={o['largest_share']:.3f} CCN={o['ccn_mean']} >10={o['ccn_gt10']} fnLOC={o['fn_nloc_mean']} types/kLOC={o['n_types']/(o['loc']/1000):.1f} gen_dropped={len(o.get('gen_dropped') or [])}")
ot = [t for t in orc if t != "broot"]
say("oracle medians (tasks covered, broot excl.): files/kLOC=%.2f largest=%.3f CCN=%.2f >10=%.3f fnLOC=%.1f" % (
    med([orc[t]["n_files"] / (orc[t]["loc"] / 1000) for t in ot]), med([orc[t]["largest_share"] for t in ot]), med([orc[t]["ccn_mean"] for t in ot]),
    med([orc[t]["ccn_gt10"] for t in ot]), med([orc[t]["fn_nloc_mean"] for t in ot])))

# ---------------- pairs ----------------
PAIRDEF = [("Multi", "Single"), ("Single-Probe", "Single"), ("Single-Extended", "Single"), ("Multi", "Single-Extended"), ("Multi-Extended", "Single-Extended-long")]
DM = [("log2_files", lambda m: lg2(m["n_files"])), ("log2_loc", lambda m: lg2(m["loc"])), ("largest_share", lambda m: m["largest_share"]),
      ("single_file", lambda m: m["single_file"]), ("log2_files_per_kloc", lambda m: lg2(m["files_per_kloc"])), ("types_per_kloc", lambda m: m["types_per_kloc"]),
      ("func_per_kloc", lambda m: m["func_per_kloc"]), ("ccn_mean", lambda m: m["ccn_mean"]), ("ccn_gt10", lambda m: m["ccn_gt10"]),
      ("ccn_gt20", lambda m: m["ccn_gt20"]), ("ccn_max", lambda m: m["ccn_max"]), ("fn_nloc_mean", lambda m: m["fn_nloc_mean"]),
      ("edges_per_module", lambda m: m["edges_per_module"]), ("d_oracle", lambda m: m["d_oracle"]), ("score", lambda m: m["score"])]
pairs = []
for a, b in PAIRDEF:
    for (g, t, s), m in cm.items():
        if s != a or t == "broot": continue
        mb = cm.get((g, t, b))
        if not mb: continue
        p = dict(gen=g, task=t, taskset="rq3" if a == "Multi-Extended" else tset(t), contrast=f"{a} - {b}", n_a=m["n_runs"], n_b=mb["n_runs"])
        for name, fn in DM:
            va, vb = fn(m), fn(mb)
            p[name + "_a"] = round(va, 4) if va is not None else None; p[name + "_b"] = round(vb, 4) if vb is not None else None
            p["d_" + name] = round(va - vb, 4) if va is not None and vb is not None else None
        pairs.append(p)
with open(f"{HERE}/pairs.csv", "w", newline="") as f:
    w = csv.DictWriter(f, list(pairs[0].keys())); w.writeheader(); [w.writerow(p) for p in pairs]

def dirsum(ps, key, eps=1e-9):
    v = [p["d_" + key] for p in ps if p["d_" + key] is not None]
    return dict(n=len(v), up=sum(1 for x in v if x > eps), down=sum(1 for x in v if x < -eps), med=med(v))
say("\n=== Paired differences (A - B) within (generation, task); counts = pairs where A > B / A < B ===")
KEYS = ["log2_files", "largest_share", "single_file", "log2_loc", "log2_files_per_kloc", "types_per_kloc", "ccn_mean", "ccn_gt10", "ccn_gt20", "fn_nloc_mean", "edges_per_module", "d_oracle", "score"]
for con in [f"{a} - {b}" for a, b in PAIRDEF]:
    for g in GENS + ["all"]:
        ps = [p for p in pairs if p["contrast"] == con and (g == "all" or p["gen"] == g)]
        if not ps: continue
        s = "; ".join(f"{k} {d['up']}/{d['down']} med {d['med']:+.3f}" for k in KEYS for d in [dirsum(ps, k)] if d["n"])
        say(f"{con:42s} {g:4s} pairs={len(ps):2d} | {s}")

# ---------------- structure vs score ----------------
say("\n=== Structure difference vs score difference across pairs (Spearman rho, permutation p) ===")
for con in ["Multi - Single", "Single-Probe - Single", "Single-Extended - Single", "Multi - Single-Extended"]:
    for g in GENS + ["all"]:
        ps = [p for p in pairs if p["contrast"] == con and (g == "all" or p["gen"] == g) and p["d_score"] is not None]
        if len(ps) < 5: continue
        out = []
        for k in ["log2_files", "largest_share", "log2_loc", "log2_files_per_kloc", "ccn_mean", "ccn_gt10", "fn_nloc_mean", "d_oracle"]:
            rho, n = spearman([p["d_" + k] for p in ps], [p["d_score"] for p in ps])
            if rho is not None: out.append(f"{k} {rho:+.2f} (p={perm_p([p['d_' + k] for p in ps], [p['d_score'] for p in ps]):.2f})")
        say(f"{con:28s} {g:4s} n={len(ps):2d} | " + "; ".join(out))
# sign agreement for the headline contrast
say("\nSign agreement, Multi - Single (pairs where Multi has more files vs where it does not):")
for g in GENS + ["all"]:
    ps = [p for p in pairs if p["contrast"] == "Multi - Single" and (g == "all" or p["gen"] == g) and p["d_score"] is not None]
    more = [p for p in ps if (p["d_log2_files"] or 0) > 0.5]; same = [p for p in ps if (p["d_log2_files"] or 0) <= 0.5]
    say(f"  {g:4s} more files (>1.41x): n={len(more)} med dScore={med([p['d_score'] for p in more])} Multi higher in {sum(p['d_score']>0 for p in more)}; "
        f"not more: n={len(same)} med dScore={med([p['d_score'] for p in same])} Multi higher in {sum(p['d_score']>0 for p in same)}")

# partial: d_score ~ d_log2_files + d_log2_loc (OLS on all Multi-Single pairs)
def ols(y, X):
    n, k = len(y), len(X[0])
    XtX = [[sum(X[i][a] * X[i][b] for i in range(n)) for b in range(k)] for a in range(k)]
    Xty = [sum(X[i][a] * y[i] for i in range(n)) for a in range(k)]
    # gaussian elimination
    M = [row[:] + [v] for row, v in zip(XtX, Xty)]
    for c in range(k):
        piv = max(range(c, k), key=lambda r: abs(M[r][c])); M[c], M[piv] = M[piv], M[c]
        for r in range(k):
            if r != c:
                f = M[r][c] / M[c][c]; M[r] = [a - f * b for a, b in zip(M[r], M[c])]
    beta = [M[i][k] / M[i][i] for i in range(k)]
    res = [y[i] - sum(beta[j] * X[i][j] for j in range(k)) for i in range(n)]
    s2 = sum(e * e for e in res) / (n - k)
    # se via inverse of XtX
    A = [row[:] + [1.0 if i == j else 0.0 for j in range(k)] for i, row in enumerate(XtX)]
    for c in range(k):
        piv = max(range(c, k), key=lambda r: abs(A[r][c])); A[c], A[piv] = A[piv], A[c]
        pv = A[c][c]; A[c] = [a / pv for a in A[c]]
        for r in range(k):
            if r != c:
                f = A[r][c]; A[r] = [a - f * b for a, b in zip(A[r], A[c])]
    se = [math.sqrt(s2 * A[i][k + i]) for i in range(k)]
    return beta, se
say("\nOLS across Multi - Single pairs (all generations): dScore = a + b1*dlog2(files) + b2*dlog2(LOC) [+ gen dummies]")
ps = [p for p in pairs if p["contrast"] == "Multi - Single" and p["d_score"] is not None and p["d_log2_files"] is not None]
for withgen in (False, True):
    X = [[1.0, p["d_log2_files"], p["d_log2_loc"]] + ([1.0 if p["gen"] == "6" else 0.0, 1.0 if p["gen"] == "6.1" else 0.0] if withgen else []) for p in ps]
    b, se = ols([p["d_score"] for p in ps], X)
    say(f"  n={len(ps)} gen dummies={withgen}: b_files={b[1]:+.2f} (se {se[1]:.2f}), b_loc={b[2]:+.2f} (se {se[2]:.2f}), intercept={b[0]:+.2f}")
X = [[1.0, p["d_log2_files"]] for p in ps]; b, se = ols([p["d_score"] for p in ps], X)
say(f"  files only: b_files={b[1]:+.2f} (se {se[1]:.2f})")
X = [[1.0, p["d_log2_loc"]] for p in ps]; b, se = ols([p["d_score"] for p in ps], X)
say(f"  LOC only: b_loc={b[1]:+.2f} (se {se[1]:.2f})")
rho, n = spearman([p["d_log2_files"] for p in ps], [p["d_log2_loc"] for p in ps]); say(f"  Spearman dlog2(files) vs dlog2(LOC) across pairs: {rho:+.2f} (n={n})")

# within (gen, task) demeaned correlation over all natural-stop cells (Single, Probe, Ext, Multi; per-run)
say("\n=== Within (generation, task) association over all natural-stop runs (values demeaned within gen x task; Spearman) ===")
G2 = collections.defaultdict(list)
for r in valid:
    if r["setup"] in ("Single", "Single-Probe", "Single-Extended", "Multi") and r["score"] is not None and r["task"] != "broot": G2[(r["gen"], r["task"])].append(r)
for k in ["n_files", "largest_share", "loc", "files_per_kloc", "ccn_mean", "ccn_gt10", "fn_nloc_mean", "types_per_kloc", "d_oracle"]:
    xs, ys = [], []
    for key, rs in G2.items():
        rs2 = [r for r in rs if r.get(k) is not None]
        if len(rs2) < 2: continue
        tr = (lambda v: math.log2(v)) if k in ("n_files", "loc", "files_per_kloc") else (lambda v: v)
        mx = sum(tr(r[k]) for r in rs2) / len(rs2); my = sum(r["score"] for r in rs2) / len(rs2)
        for r in rs2: xs.append(tr(r[k]) - mx); ys.append(r["score"] - my)
    rho, n = spearman(xs, ys)
    say(f"  {k:16s} rho={rho:+.2f} n={n} p={perm_p(xs, ys):.3f}")

# Single across generations (same task)
say("\n=== Single across generations, same task (task-level cell means) ===")
for s in ["Single", "Multi"]:
    for g1, g2 in [("5.6", "6"), ("5.6", "6.1"), ("6", "6.1")]:
        ts = [t for (g, t, ss) in cm if g == g1 and ss == s and (g2, t, s) in cm and t != "broot"]
        if not ts: continue
        d = [lg2(cm[(g2, t, s)]["n_files"]) - lg2(cm[(g1, t, s)]["n_files"]) for t in ts]
        dl = [cm[(g2, t, s)]["largest_share"] - cm[(g1, t, s)]["largest_share"] for t in ts]
        dc = [cm[(g2, t, s)]["ccn_mean"] - cm[(g1, t, s)]["ccn_mean"] for t in ts if cm[(g2, t, s)]["ccn_mean"] and cm[(g1, t, s)]["ccn_mean"]]
        dloc = [lg2(cm[(g2, t, s)]["loc"]) - lg2(cm[(g1, t, s)]["loc"]) for t in ts]
        dfpk = [lg2(cm[(g2, t, s)]["files_per_kloc"]) - lg2(cm[(g1, t, s)]["files_per_kloc"]) for t in ts]
        say(f"  {s:6s} {g2} vs {g1}: tasks={len(ts)} more files in {sum(x>0 for x in d)} / fewer in {sum(x<0 for x in d)} (median x{2**med(d):.2f}); "
            f"files/kLOC up in {sum(x>0 for x in dfpk)} (median x{2**med(dfpk):.2f}); LOC median x{2**med(dloc):.2f}; largest share down in {sum(x<0 for x in dl)} (median {med(dl):+.2f}); CCN mean down in {sum(x<0 for x in dc)}/{len(dc)} (median {med(dc):+.2f})")

# Oracle closeness: which setup is closer, and does closer go with higher score
say("\n=== Distance to oracle (mean |log ratio| of files/kLOC, largest share, mean CCN, mean fn length) ===")
for g in GENS:
    for s in ["Single", "Single-Probe", "Single-Extended", "Multi"]:
        v = [cm[k]["d_oracle"] for k in cm if k[0] == g and k[2] == s and k[1] != "broot" and cm[k]["d_oracle"] is not None]
        comp = {x: med([cm[k][x] for k in cm if k[0] == g and k[2] == s and k[1] != "broot"]) for x in ("d_files_per_kloc", "d_largest_share", "d_ccn_mean", "d_fn_nloc")}
        if v: say(f"  {g:4s} {s:16s} n={len(v):2d} median d_oracle={med(v):.2f} components " + " ".join(f"{a}={b:.2f}" for a, b in comp.items() if b is not None))
OUT.close()

# ---------------- per-run single-file counts (check of the RQ3struct claims) ----------------
OUT = open(f"{HERE}/summary.txt", "a")
say("\n=== Per-run single-file counts (largest file >= 90% of product LOC), all run sets incl. broot ===")
for g in GENS:
    for s in ["Single", "Single-Probe", "Single-Extended", "Single-Extended-long", "Multi", "Multi-Extended"]:
        rs = [r for r in valid if r["gen"] == g and r["setup"] == s]
        if rs: say(f"  {g:4s} {s:21s} single-file {sum(r['single_file'] for r in rs)}/{len(rs)}  median files {med([r['n_files'] for r in rs])}")
    sl = [r for r in valid if r["gen"] == g and r["setup"].startswith("Single")]
    ml = [r for r in valid if r["gen"] == g and r["setup"].startswith("Multi")]
    say(f"  {g:4s} all Single-like: {sum(r['single_file'] for r in sl)}/{len(sl)}; all Multi-like: {sum(r['single_file'] for r in ml)}/{len(ml)}")
OUT.close()

# ---------------- size control within (gen, task); language consistency ----------------
OUT = open(f"{HERE}/summary.txt", "a")
say("\n=== Within (gen, task) OLS on demeaned values, natural-stop runs: score ~ log2(files) + log2(LOC) ===")
xs1, xs2, ys = [], [], []
for key, rs in G2.items():
    rs2 = [r for r in rs if r["n_files"] and r["loc"]]
    if len(rs2) < 2: continue
    a = [math.log2(r["n_files"]) for r in rs2]; b = [math.log2(r["loc"]) for r in rs2]; y = [r["score"] for r in rs2]
    ma, mb, my = sum(a) / len(a), sum(b) / len(b), sum(y) / len(y)
    xs1 += [v - ma for v in a]; xs2 += [v - mb for v in b]; ys += [v - my for v in y]
for name, X in [("files only", [[x] for x in xs1]), ("LOC only", [[x] for x in xs2]), ("files + LOC", [[x, z] for x, z in zip(xs1, xs2)])]:
    b, se = ols(ys, [[1.0] + x for x in X])
    say(f"  {name:12s} n={len(ys)} " + ", ".join(f"b{i}={b[i]:+.2f} (se {se[i]:.2f})" for i in range(1, len(b))) + "  [points per doubling]")
# same-language pairs
ps = [p for p in pairs if p["contrast"] == "Multi - Single"]
lang = {(r["gen"], r["task"], r["setup"]): set() for r in valid}
for r in valid: lang[(r["gen"], r["task"], r["setup"])].add(r["lang"])
same = [p for p in ps if lang.get((p["gen"], p["task"], "Multi")) == lang.get((p["gen"], p["task"], "Single")) and len(lang.get((p["gen"], p["task"], "Multi"), ())) == 1]
say(f"\nMulti - Single pairs with the same single implementation language on both sides: {len(same)}/{len(ps)}")
for k in ["log2_files", "largest_share", "ccn_mean", "fn_nloc_mean", "score"]:
    d = dirsum(same, k); say(f"  same-language {k}: Multi>Single {d['up']}, < {d['down']}, median {d['med']:+.3f}")
say(f"agent runs written in the oracle's language: {sum(1 for r in valid if r['lang'] == r['oracle_lang'])}/{len(valid)}")

# ---------------- compact table (candidate replacement for the Section 5.3 case figure) ----------------
say("\n=== Compact table: natural-stop sets (RQ1 random 15 + RQ2 hard 5), task-level medians; oracle = median over the same 20 tasks ===")
tasks20 = sorted({k[1] for k in cm if k[1] != "broot" and k[2] == "Multi"})
def colvals(g, s):
    ks = [(g, t, s) for t in tasks20 if (g, t, s) in cm and (g, t, "Multi") in cm and (g, t, "Single") in cm]
    ms = [cm[k] for k in ks]
    runs = [r for r in valid if r["gen"] == g and r["setup"] == s and r["task"] in tasks20]
    return dict(n=len(ms), files=med([m["n_files"] for m in ms]), single=f"{sum(r['single_file'] for r in runs)}/{len(runs)}",
                largest=med([m["largest_share"] for m in ms]), loc=med([m["loc"] for m in ms]), fpk=med([m["files_per_kloc"] for m in ms]),
                ccn=med([m["ccn_mean"] for m in ms]), gt10=med([m["ccn_gt10"] for m in ms]), fnl=med([m["fn_nloc_mean"] for m in ms]),
                tpk=med([m["types_per_kloc"] for m in ms]), dor=med([m["d_oracle"] for m in ms]), score=med([m["score"] for m in ms]))
ocol = dict(files=med([orc[t]["n_files"] for t in tasks20]), largest=med([orc[t]["largest_share"] for t in tasks20]), loc=med([orc[t]["loc"] for t in tasks20]),
            fpk=med([orc[t]["n_files"] / (orc[t]["loc"] / 1000) for t in tasks20]), ccn=med([orc[t]["ccn_mean"] for t in tasks20]),
            gt10=med([orc[t]["ccn_gt10"] for t in tasks20]), fnl=med([orc[t]["fn_nloc_mean"] for t in tasks20]),
            tpk=med([orc[t]["n_types"] / (orc[t]["loc"] / 1000) for t in tasks20]))
cols_ = [(g, s) for g in GENS for s in ("Single", "Multi")]
V = {c: colvals(*c) for c in cols_}
def fmt(v, f): return "--" if v is None else (f.format(v) if not isinstance(v, str) else v)
lines = ["| Metric | " + " | ".join(f"{g} {s}" for g, s in cols_) + " | Oracle |", "|---|" + "---:|" * (len(cols_) + 1)]
for lab, key, f in [("Tasks", "n", "{:d}"), ("Files (median)", "files", "{:.1f}"), ("Single-file runs", "single", "{}"), ("Largest-file share", "largest", "{:.2f}"),
                    ("LOC (median)", "loc", "{:,.0f}"), ("Files per kLOC", "fpk", "{:.1f}"), ("Types per kLOC", "tpk", "{:.1f}"), ("Mean CCN per function", "ccn", "{:.1f}"),
                    ("Functions with CCN > 10", "gt10", "{:.0%}"), ("Mean function length (LOC)", "fnl", "{:.0f}"), ("Distance to oracle", "dor", "{:.2f}"), ("Score (median, %)", "score", "{:.1f}")]:
    lines.append(f"| {lab} | " + " | ".join(fmt(V[c].get(key), f) for c in cols_) + " | " + fmt(ocol.get(key) if key not in ("n", "single", "dor", "score") else None, f) + " |")
# direction row
for lab, key, sgn in [("Multi more files (pairs)", "log2_files", 1), ("Multi lower largest-file share", "largest_share", -1), ("Multi lower mean CCN", "ccn_mean", -1), ("Multi higher score", "score", 1)]:
    cells_ = []
    for g in GENS:
        pp = [p for p in pairs if p["contrast"] == "Multi - Single" and p["gen"] == g and p["d_" + key] is not None]
        d = dirsum(pp, key); n = d["up"] if sgn > 0 else d["down"]
        cells_ += ["", f"{n}/{d['n']}"]
    lines.append(f"| {lab} | " + " | ".join(cells_) + " | |")
tab = "\n".join(lines); say(tab)
open(f"{HERE}/table_compact.md", "w").write(tab + "\n")
OUT.close()
