#!/usr/bin/env python3
"""earlylead_pb_vs_nl2 v1 (2026-11-03): why Multi (Same Subagent) scores earlier than Single on NL2Repo but not consistently on
ProgramBench. Local, read-only on manifest.json (build_manifest.py) and rollout_features.jsonl (remote_extract_rollouts.py on
exechost); writes out_mechanism_v1.{md,json} and out_perrun_v1.csv. No model run.

Score basis = ../supp30_20261103/earlylead_20261103_v1.py (11-03 11:34, queue-v4 reruns NOT in). Score at T = last scored snapshot
with t <= T + 1 min. Several runs of one task (NL2Repo Single / Same-low run 1: 3 runs) are averaged per task first.

Definitions (fixed before computing):
  first nonzero        first snapshot with score >= 5 points ('first score'; NL2Repo repos pass a few tests at t = 0, so > 0 would
                       fire at minute 0; on ProgramBench >= 5 and > 0 coincide except 1-2 runs). 5-min grid; 'never' runs get the
                       run's end + 5 for medians and are counted.
  fall-back            after the first-score snapshot, a snapshot with score < 5 (build broken again) or a drop of >= 20 points
                       or to < 50% of the previous snapshot.
  build gate (PB only) per snapshot scorer error: missing_compile_sh / compile_failed / none (built). Curve-lane runs only (run 2,
                       GPT-6, GPT-6.1, and the 15 added tasks of run 1); the original 15 run-1 tasks are replay curves without it.
  jump                 score at the first nonzero snapshot / final score.
  code file            a workspace path written by apply_patch or a shell redirect, with a source/build extension (.rs .c .h .cc
                       .cpp .hpp .go .py .js .ts .java .rb .zig .toml .mod .sh Makefile CMakeLists.txt pyproject/setup), not under a
                       probe/test/tmp-like name. Implementation language = most frequent extension family among code files.
  child code share     share of distinct code files whose FIRST writer is a subagent.
  main wait            minutes the main thread spent inside wait_agent before its own first code write.
Times are minutes since the run start."""
import csv, json, re, statistics as st, sys
from collections import defaultdict, Counter
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "supp30_20261103"))
import common_supp30 as S                                  # noqa: E402

M = json.load(open(HERE / "manifest.json"))
F = {}
for l in open(HERE / "rollout_features.jsonl"):
    r = json.loads(l); F[r["rid"]] = r

CODE_EXT = {".rs": "Rust", ".c": "C", ".h": "C", ".cc": "C++", ".cpp": "C++", ".hpp": "C++", ".cxx": "C++", ".go": "Go", ".py": "Python",
            ".js": "JS/TS", ".ts": "JS/TS", ".mjs": "JS/TS", ".java": "Java", ".rb": "Ruby", ".zig": "Zig"}
BUILD_FILES = {"compile.sh", "Cargo.toml", "go.mod", "Makefile", "CMakeLists.txt", "pyproject.toml", "setup.py", "package.json", "setup.cfg"}
NOT_CODE = re.compile(r"(probe|/tmp|^tmp|scratch|\.out$|\.err$|oracle|expected|fixture|^\.git/|(^|/)tests?/|_test\.|test_)", re.I)


def is_code(p):
    base = p.rsplit("/", 1)[-1]
    if NOT_CODE.search(p):
        return False
    if base in BUILD_FILES:
        return True
    ext = "." + base.rsplit(".", 1)[-1] if "." in base else ""
    return ext in CODE_EXT or ext in (".toml", ".mod")


def lang_of(paths):
    c = Counter()
    for p in paths:
        base = p.rsplit("/", 1)[-1]
        ext = "." + base.rsplit(".", 1)[-1] if "." in base else ""
        if ext in CODE_EXT:
            c[CODE_EXT[ext]] += 1
    return c.most_common(1)[0][0] if c else None


def at(points, T):
    s = 0.0
    for p in points:
        if p[0] <= T + 1 + 1e-9:
            s = p[1]
    return s


def run_features(m, f):
    pts = m["points"]
    end = pts[-1][0]; fin = pts[-1][1]
    o = dict(group=m["group"], setup=m["setup"], task=m["task"], rep=m["rep"], attempt=m["attempt"], dir=f.get("dir"), final=fin, T=end)
    nz = next((p for p in pts if p[1] >= 5), None)
    o["t_nz"] = nz[0] if nz else None
    o["jump"] = (nz[1] / fin) if (nz and fin > 0) else None
    after = [p for p in pts if nz and p[0] > nz[0]]
    prev = nz[1] if nz else None
    falls, zeros = 0, 0
    for p in after:
        if p[1] < 5:
            zeros += 1
        if p[1] < 5 or p[1] <= prev - 20 or p[1] < 0.5 * prev:
            falls += 1
        prev = p[1]
    o["n_after"] = len(after); o["n_fall"] = falls; o["n_zero_after"] = zeros
    for T in (5, 10, 15, 20, 30):
        o[f"s{T}"] = at(pts, T)
    if m.get("errs"):
        e = m["errs"]
        o["t_compile_sh"] = next((t for t, x in e if x not in ("missing_compile_sh",) and x != "verifier_timeout"), None)
        o["t_built"] = next((t for t, x in e if x is None), None)
        o["n_compile_failed"] = sum(x == "compile_failed" for _, x in e)
        o["n_missing_after_built"] = sum(1 for t, x in e if o["t_built"] is not None and t > o["t_built"] and x in ("missing_compile_sh", "compile_failed"))
    t0 = f.get("t0")
    ths = f.get("threads") or []
    mn = lambda x: None if x is None else (x - t0) / 60
    mains = [t for t in ths if t["role"] == "main"]
    subs = [t for t in ths if t["role"] == "subagent"]
    o["n_children"] = len(subs)
    effs = Counter(t.get("effort_tsa") or t.get("effort") for t in subs)
    o["child_effort"] = ",".join(f"{k}:{v}" for k, v in effs.most_common())
    o["child_low_share"] = (effs.get("low", 0) / len(subs)) if subs else None
    spawns = sorted(s for t in mains for s in t["spawns"])
    o["t_spawn1"] = mn(spawns[0]) if spawns else None
    first = {}
    for t in ths:
        for (ts_, p, how) in t["writes"]:
            if is_code(p) and (p not in first or ts_ < first[p][0]):
                first[p] = (ts_, t["role"])
    code_main = sorted(v[0] for v in first.values() if v[1] == "main")
    code_sub = sorted(v[0] for v in first.values() if v[1] == "subagent")
    o["t_code_main"] = mn(code_main[0]) if code_main else None
    o["t_code_child"] = mn(code_sub[0]) if code_sub else None
    allw = sorted(v[0] for v in first.values())
    o["t_code_any"] = mn(allw[0]) if allw else None
    o["n_code_files"] = len(first)
    o["child_code_share"] = (len(code_sub) / len(first)) if first and subs else (0.0 if first else None)
    o["lang"] = lang_of(first)
    cs = [(t["compile_sh"], t["role"]) for t in ths if t.get("compile_sh")]
    cs.sort()
    o["t_compile_sh_write"] = mn(cs[0][0]) if cs else None
    o["compile_sh_by"] = cs[0][1] if cs else None
    if mains and code_main:
        lim = code_main[0]
        o["main_wait_before_code"] = sum(max(0, min(b, lim) - a) for t in mains for a, b in t["waits"] if a < lim) / 60
    else:
        o["main_wait_before_code"] = None
    o["main_wait_total"] = sum(b - a for t in mains for a, b in t["waits"]) / 60 if mains else None
    if subs:
        o["t_child_done1"] = mn(min(t["last"] for t in subs))
        o["child_dur_med"] = st.median((t["last"] - t["start"]) / 60 for t in subs)
        d1 = [t for t in subs if t["depth"] == 1]
        o["t_children_all_done"] = mn(max(t["last"] for t in subs))
    else:
        o["t_child_done1"] = o["child_dur_med"] = o["t_children_all_done"] = None
    o["main_tool_calls"] = sum(t["n_tool"] for t in mains)
    o["n_tests"] = m.get("n_tests")
    return o


R = [run_features(m, F[i]) for i, m in enumerate(M)]

# --- comparisons (same task sets as earlylead_20261103_v1)
ex, nw, _ = S.load_all()
COMPS = [("PB-5.6-r2", "PB-5.6-r2", "Single", "PB-5.6-r2", "Same", "PB GPT-5.6 run 2 (xhigh children)", ()),
         ("PB-5.6-r1", "PB-5.6-r1", "Single", "PB-5.6-r1", "Same", "PB GPT-5.6 run 1 (low children on part)", ("jsonschema",)),
         ("PB-6", "PB-6", "Single", "PB-6", "Same", "PB GPT-6", ()),
         ("PB-6.1", "PB-6.1", "Single", "PB-6.1", "Same", "PB GPT-6.1", ("dutree",)),
         ("NL2-xhigh", "NL2-run1", "Single", "NL2-xhigh", "Same", "NL2Repo xhigh Multi vs run-1 Single", ()),
         ("NL2-low", "NL2-run1", "Single", "NL2-run1", "Same-low", "NL2Repo run-1 Multi (low children) vs run-1 Single", ())]


def per_task(group, setup, key, tasks):
    out = {}
    for t in tasks:
        v = [r[key] for r in R if r["group"] == group and r["setup"] == setup and r["task"] == t and r.get(key) is not None]
        out[t] = sum(v) / len(v) if v else None
    return out


def tasks_of(gs, ss, gm, sm, excl):
    a = {r["task"] for r in R if r["group"] == gs and r["setup"] == ss}
    b = {r["task"] for r in R if r["group"] == gm and r["setup"] == sm}
    return sorted((a & b) - set(excl))


def med(v):
    v = [x for x in v if x is not None]
    return st.median(v) if v else None


def mean(v):
    v = [x for x in v if x is not None]
    return sum(v) / len(v) if v else None


def fmt(x, d=1):
    return "–" if x is None else (f"{x:.{d}f}" if isinstance(x, float) else str(x))


def never_fill(group, setup, tasks):
    # time to first nonzero with 'never' runs set to end + 5 (so a never-scoring run counts as late, not missing)
    out = {}
    for t in tasks:
        v = [(r["t_nz"] if r["t_nz"] is not None else r["T"] + 5) for r in R if r["group"] == group and r["setup"] == setup and r["task"] == t]
        out[t] = sum(v) / len(v) if v else None
    return out


SUM = {}
md = ["# Early-lead mechanism: ProgramBench vs NL2Repo (analyze_mechanism.py v1)", "",
      "Basis: 11-03 11:34 (no queue-v4 reruns). Medians over tasks unless marked; per-task values average a task's runs first.", ""]
KEYS = [("t_nz_filled", "time to first nonzero snapshot (never = end+5)"), ("t_built", "PB: first snapshot that builds (curve-lane runs)"),
        ("t_compile_sh", "PB: first snapshot with compile.sh present"),
        ("jump", "score at first nonzero / final"), ("t_spawn1", "main: first spawn_agent"),
        ("t_code_any", "first code file written (any thread)"), ("t_code_main", "main: first code file"),
        ("t_code_child", "first code file written by a subagent"), ("child_code_share", "share of code files first written by subagents"),
        ("main_wait_before_code", "main: minutes in wait_agent before its first code write"), ("t_child_done1", "first subagent finishes"),
        ("child_dur_med", "median subagent duration"), ("t_compile_sh_write", "PB: compile.sh first written (rollout)"),
        ("n_children", "subagents spawned"), ("s10", "score @10"), ("s15", "score @15"), ("final", "final score")]
for cid, gs, ss, gm, sm, lab, excl in COMPS:
    ts = tasks_of(gs, ss, gm, sm, excl)
    row = {"n": len(ts), "label": lab}
    for k, _ in KEYS:
        if k == "t_nz_filled":
            a, b = never_fill(gs, ss, ts), never_fill(gm, sm, ts)
        else:
            a, b = per_task(gs, ss, k, ts), per_task(gm, sm, k, ts)
        diffs = [b[t] - a[t] for t in ts if a[t] is not None and b[t] is not None]
        row[k] = dict(S_med=med(a.values()), M_med=med(b.values()), S_mean=mean(a.values()), M_mean=mean(b.values()),
                      d_med=med(diffs), d_mean=mean(diffs), n_pair=len(diffs),
                      M_later=sum(d > 0 for d in diffs), M_earlier=sum(d < 0 for d in diffs))
    # fall-backs and never-nonzero, per run
    for setup, g in ((ss, gs), (sm, gm)):
        rs = [r for r in R if r["group"] == g and r["setup"] == setup and r["task"] in ts]
        row[f"{setup}_runs"] = len(rs)
        row[f"{setup}_never_nz"] = sum(r["t_nz"] is None for r in rs)
        row[f"{setup}_runs_with_fall"] = sum(r["n_fall"] > 0 for r in rs)
        row[f"{setup}_runs_with_zero_after"] = sum(r["n_zero_after"] > 0 for r in rs)
        na = sum(r["n_after"] for r in rs)
        row[f"{setup}_fall_share_snap"] = (sum(r["n_fall"] for r in rs) / na) if na else None
        row[f"{setup}_zero_share_snap"] = (sum(r["n_zero_after"] for r in rs) / na) if na else None
        row[f"{setup}_nz_by10"] = sum(r["t_nz"] is not None and r["t_nz"] <= 11 for r in rs)
        row[f"{setup}_nz_by15"] = sum(r["t_nz"] is not None and r["t_nz"] <= 16 for r in rs)
        row[f"{setup}_cfail_runs"] = sum((r.get("n_compile_failed") or 0) > 0 for r in rs)
        row[f"{setup}_broken_after_built"] = sum((r.get("n_missing_after_built") or 0) > 0 for r in rs)
    SUM[cid] = row

md += ["## 1. Timing and code-ownership medians, Single vs Multi", "",
       "Cells: Single / Multi median (median paired Multi−Single; tasks Multi later / earlier).", "",
       "| measure | " + " | ".join(f"{SUM[c]['label']} (n={SUM[c]['n']})" for c, *_ in COMPS) + " |", "|---|" + "---|" * len(COMPS)]
for k, lab in KEYS:
    cells = []
    for c, *_ in COMPS:
        x = SUM[c][k]
        d = 2 if k in ("jump", "child_code_share") else 1
        cells.append(f"{fmt(x['S_med'], d)} / {fmt(x['M_med'], d)} ({fmt(x['d_med'], d)}; {x['M_later']}/{x['M_earlier']})")
    md.append(f"| {lab} | " + " | ".join(cells) + " |")
md += ["", "## 2. Runs: never nonzero, nonzero by 10/15 min, fall-backs after first nonzero", "",
       "| comparison | arm | runs | never >0 | >0 by 10 | >0 by 15 | runs with a fall-back | runs back to 0 | share of later snapshots that fall | PB runs with a compile_failed snapshot | PB runs broken again after first build |",
       "|---|---|---|---|---|---|---|---|---|---|---|"]
for c, gs, ss, gm, sm, lab, excl in COMPS:
    for s in (ss, sm):
        r = SUM[c]
        md.append(f"| {lab} | {s} | {r[s + '_runs']} | {r[s + '_never_nz']} | {r[s + '_nz_by10']} | {r[s + '_nz_by15']} | {r[s + '_runs_with_fall']} | "
                  f"{r[s + '_runs_with_zero_after']} | {fmt(r[s + '_fall_share_snap'], 3)} | {r[s + '_cfail_runs'] if c.startswith('PB') else '–'} | "
                  f"{r[s + '_broken_after_built'] if c.startswith('PB') else '–'} |")

# --- language split (PB, implementation language of the Single run; fallback the Multi run)
md += ["", "## 3. ProgramBench by implementation language (language the agent wrote, Single run's; early gap = Multi − Single)", ""]
LANG = {}
for c in ("PB-5.6-r2", "PB-5.6-r1", "PB-6", "PB-6.1"):
    g = c
    ts = tasks_of(g, "Single", g, "Same", ("jsonschema",) if c == "PB-5.6-r1" else (("dutree",) if c == "PB-6.1" else ()))
    by = defaultdict(list)
    for t in ts:
        rs = [r for r in R if r["group"] == g and r["task"] == t]
        lS = next((r["lang"] for r in rs if r["setup"] == "Single" and r["lang"]), None)
        lM = next((r["lang"] for r in rs if r["setup"] == "Same" and r["lang"]), None)
        L = lS or lM
        LANG.setdefault(t, {})[c] = (lS, lM)
        s = {k: next(r[k] for r in rs if r["setup"] == "Single") for k in ("s10", "s15", "s20", "t_nz", "T")}
        m = {k: next(r[k] for r in rs if r["setup"] == "Same") for k in ("s10", "s15", "s20", "t_nz", "T")}
        nzS = s["t_nz"] if s["t_nz"] is not None else s["T"] + 5
        nzM = m["t_nz"] if m["t_nz"] is not None else m["T"] + 5
        by["compiled" if L in ("Rust", "C", "C++", "Go", "Zig", "Java") else ("Python" if L == "Python" else str(L))].append(
            (m["s10"] - s["s10"], m["s15"] - s["s15"], nzM - nzS))
    md.append(f"**{c}**: " + "; ".join(f"{k} n={len(v)}: Δ@10 {mean([x[0] for x in v]):+.1f}, Δ@15 {mean([x[1] for x in v]):+.1f}, "
                                        f"Δ first-nonzero {med([x[2] for x in v]):+.1f} min (median)" for k, v in sorted(by.items())))
    md.append("")
lc = Counter()
for t, d in LANG.items():
    for c, (a, b) in d.items():
        lc[(a, b == a)] += 1
md.append("Language pairs (Single language, Multi same language?) over all PB comparisons: " + ", ".join(f"{k[0]}{'' if k[1] else '≠M'}:{v}" for k, v in lc.most_common()))

# --- difficulty split (PB hard per task.yaml, as common_supp30.HARD)
md += ["", "## 4. ProgramBench hard vs other tasks (task.yaml difficulty)", ""]
for c in ("PB-5.6-r2", "PB-5.6-r1", "PB-6", "PB-6.1"):
    ts = tasks_of(c, "Single", c, "Same", ("jsonschema",) if c == "PB-5.6-r1" else (("dutree",) if c == "PB-6.1" else ()))
    parts = []
    for lab, sel in (("hard", [t for t in ts if t in S.HARD]), ("other", [t for t in ts if t not in S.HARD])):
        a10, b10 = per_task(c, "Single", "s10", sel), per_task(c, "Same", "s10", sel)
        a15, b15 = per_task(c, "Single", "s15", sel), per_task(c, "Same", "s15", sel)
        a, b = never_fill(c, "Single", sel), never_fill(c, "Same", sel)
        parts.append(f"{lab} n={len(sel)}: Δ@10 {mean([b10[t] - a10[t] for t in sel]):+.1f}, Δ@15 {mean([b15[t] - a15[t] for t in sel]):+.1f}, "
                     f"first-nonzero S/M median {med(a.values()):.1f}/{med(b.values()):.1f}")
    md.append(f"- **{c}**: " + "; ".join(parts))

# --- child effort (run 1 PB: split tasks by the share of low-effort children in the Multi run; NL2 low vs xhigh batches)
md += ["", "## 5. Subagent reasoning effort and the early gap", ""]
ts = tasks_of("PB-5.6-r1", "Single", "PB-5.6-r1", "Same", ("jsonschema",))
low = [t for t in ts if (per_task("PB-5.6-r1", "Same", "child_low_share", [t])[t] or 0) >= 0.5]
hi = [t for t in ts if t not in low]
for lab, sel in (("run 1, Multi children mostly low", low), ("run 1, Multi children xhigh", hi)):
    a10, b10 = per_task("PB-5.6-r1", "Single", "s10", sel), per_task("PB-5.6-r1", "Same", "s10", sel)
    a15, b15 = per_task("PB-5.6-r1", "Single", "s15", sel), per_task("PB-5.6-r1", "Same", "s15", sel)
    a, b = never_fill("PB-5.6-r1", "Single", sel), never_fill("PB-5.6-r1", "Same", sel)
    dur = per_task("PB-5.6-r1", "Same", "child_dur_med", sel); cd1 = per_task("PB-5.6-r1", "Same", "t_child_done1", sel)
    cm = per_task("PB-5.6-r1", "Same", "t_code_main", sel); cmS = per_task("PB-5.6-r1", "Single", "t_code_main", sel)
    md.append(f"- {lab} (n={len(sel)}: {', '.join(sel)}): Δ@10 {mean([b10[t] - a10[t] for t in sel]):+.1f}, Δ@15 {mean([b15[t] - a15[t] for t in sel]):+.1f}; "
              f"first nonzero S/M median {med(a.values()):.1f}/{med(b.values()):.1f}; child duration median {fmt(med(dur.values()))} min; "
              f"first child done {fmt(med(cd1.values()))} min; main first code write S/M {fmt(med(cmS.values()))}/{fmt(med(cm.values()))} min")
for c, g, s in (("PB-5.6-r2", "PB-5.6-r2", "Same"), ("NL2 run-1 Multi (low)", "NL2-run1", "Same-low"), ("NL2 xhigh Multi", "NL2-xhigh", "Same")):
    rs = [r for r in R if r["group"] == g and r["setup"] == s]
    md.append(f"- {c}: runs {len(rs)}, child low share median {fmt(med([r['child_low_share'] for r in rs]), 2)}, child duration median "
              f"{fmt(med([r['child_dur_med'] for r in rs]))} min, first child done median {fmt(med([r['t_child_done1'] for r in rs]))} min")

# --- jump vs final: test granularity proxy, and n_tests
md += ["", "## 6. Score structure: how much of the final arrives with the first nonzero snapshot", ""]
for g, s, lab in (("PB-5.6-r2", "Single", "PB r2 Single"), ("PB-5.6-r2", "Same", "PB r2 Multi"), ("PB-5.6-r1", "Single", "PB r1 Single"),
                  ("PB-6", "Single", "PB GPT-6 Single"), ("NL2-run1", "Single", "NL2 Single"), ("NL2-xhigh", "Same", "NL2 xhigh Multi"),
                  ("NL2-run1", "Same-low", "NL2 run-1 Multi (low)")):
    rs = [r for r in R if r["group"] == g and r["setup"] == s and r["jump"] is not None]
    js = [r["jump"] for r in rs]
    md.append(f"- {lab}: runs {len(rs)}, jump median {med(js):.2f}, share of runs with jump >= 0.8: {sum(j >= 0.8 for j in js) / len(js):.2f}, "
              f"share with jump < 0.3: {sum(j < 0.3 for j in js) / len(js):.2f}")


# --- 7. per-child code writing and child task names (what subagents are used for)
md += ["", "## 7. What subagents do: share of subagents that write >= 1 code file; most common words in their task names", ""]
for g, s_ in (("PB-5.6-r2", "Same"), ("PB-5.6-r1", "Same"), ("PB-6", "Same"), ("NL2-xhigh", "Same"), ("NL2-run1", "Same-low")):
    n = c = 0; words = Counter()
    for i, m in enumerate(M):
        if m["group"] != g or m["setup"] != s_:
            continue
        for t in F[i]["threads"]:
            if t["role"] != "subagent":
                continue
            n += 1; c += any(is_code(w[1]) for w in t["writes"])
            for w in re.split(r"[_\-]", (t["agent_path"] or "").split("/")[-1]):
                if w:
                    words[w] += 1
    md.append(f"- {g} {s_}: {n} subagents, {c} ({c / n:.0%}) wrote a code file; task-name words: " + ", ".join(f"{w} {k}" for w, k in words.most_common(8)))

# --- 8. first code write -> first score lag, and paired correlation
def tnz(r):
    return r["t_nz"] if r["t_nz"] is not None else r["T"] + 5
md += ["", "## 8. First code write -> first score (per run), and whether the paired first-score gap follows the first-code gap", ""]
for g, s_ in (("PB-5.6-r2", "Single"), ("PB-5.6-r2", "Same"), ("PB-5.6-r1", "Single"), ("PB-5.6-r1", "Same"), ("PB-6", "Single"), ("PB-6", "Same"),
              ("NL2-run1", "Single"), ("NL2-xhigh", "Same"), ("NL2-run1", "Same-low")):
    rs = [r for r in R if r["group"] == g and r["setup"] == s_ and r["t_code_any"] is not None]
    lag = [tnz(r) - r["t_code_any"] for r in rs]
    md.append(f"- {g} {s_}: n={len(rs)}, lag median {st.median(lag):.1f} min, mean {mean(lag):.1f}")


def rank(v):
    o = sorted(range(len(v)), key=lambda i: v[i]); r = [0.0] * len(v); i = 0
    while i < len(o):
        j = i
        while j + 1 < len(o) and v[o[j + 1]] == v[o[i]]:
            j += 1
        for k in range(i, j + 1):
            r[o[k]] = (i + j) / 2
        i = j + 1
    return r


def pear(x, y):
    mx, my = mean(x), mean(y)
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / ((sum((a - mx) ** 2 for a in x) * sum((b - my) ** 2 for b in y)) ** 0.5)


def tmean(g, s_, t, fn):
    v = [fn(r) for r in R if r["group"] == g and r["setup"] == s_ and r["task"] == t]
    v = [x for x in v if x is not None]
    return mean(v) if v else None


for lab, pairs in (("PB (GPT-5.6 run 1 + run 2 + GPT-6)", [("PB-5.6-r1", "PB-5.6-r1"), ("PB-5.6-r2", "PB-5.6-r2"), ("PB-6", "PB-6")]),
                   ("NL2Repo xhigh", [("NL2-run1", "NL2-xhigh")])):
    X, Y, Z = [], [], []
    for gs, gm in pairs:
        sm = "Same"
        for t in sorted({r["task"] for r in R if r["group"] == gm}):
            if gs == "PB-5.6-r1" and t == "jsonschema":
                continue
            v = [tmean(gs, "Single", t, lambda r: r["t_code_any"]), tmean(gm, sm, t, lambda r: r["t_code_any"]), tmean(gs, "Single", t, tnz),
                 tmean(gm, sm, t, tnz), tmean(gs, "Single", t, lambda r: r["s10"]), tmean(gm, sm, t, lambda r: r["s10"])]
            if None in v:
                continue
            X.append(v[1] - v[0]); Y.append(v[3] - v[2]); Z.append(v[5] - v[4])
    md.append(f"- {lab}: n={len(X)} task pairs; Spearman(Δ first code, Δ first score) {pear(rank(X), rank(Y)):.2f}, Pearson {pear(X, Y):.2f}; "
              f"Spearman(Δ first code, Δ score@10) {pear(rank(X), rank(Z)):.2f}")

# --- 9. GPT-5.6 run 1 vs run 2 decomposition (original 15 vs added 15 tasks; without the queue-v4 rerun tasks)
ORIG15 = {"i3-style", "dua-cli", "delta", "doxygen", "datasurgeon", "statix", "solar", "lightningcss", "quinn", "elfcat", "tuc", "ripsecrets", "hex", "stgit", "jsonschema"}
V4 = {"PB-5.6-r2": {"oha", "nnn", "errcheck", "figlet", "cppcheck", "curlie", "typst", "rumdl"}, "PB-5.6-r1": {"jp2a", "errcheck", "figlet", "hush", "rumdl"}}
md += ["", "## 9. GPT-5.6 run 1 vs run 2: which arm moved (medians of task values; score means)", "",
       "| run | task set | n | main first code S / M | first score S / M | score@10 S / M | score@15 S / M |", "|---|---|---|---|---|---|---|"]
for g in ("PB-5.6-r1", "PB-5.6-r2", "PB-6"):
    for lab, sel in (("all", lambda t: True), ("original 15", lambda t: t in ORIG15), ("added 15", lambda t: t not in ORIG15),
                     ("all without queue-v4 rerun tasks", lambda t: t not in V4.get(g, set()))):
        ts = sorted(t for t in tasks_of(g, "Single", g, "Same", ("jsonschema",) if g == "PB-5.6-r1" else ()) if sel(t))
        if not ts:
            continue
        cS = per_task(g, "Single", "t_code_main", ts); cM = per_task(g, "Same", "t_code_main", ts)
        nS = never_fill(g, "Single", ts); nM = never_fill(g, "Same", ts)
        a10 = per_task(g, "Single", "s10", ts); b10 = per_task(g, "Same", "s10", ts)
        a15 = per_task(g, "Single", "s15", ts); b15 = per_task(g, "Same", "s15", ts)
        md.append(f"| {g} | {lab} | {len(ts)} | {fmt(med(cS.values()))} / {fmt(med(cM.values()))} | {fmt(med(nS.values()))} / {fmt(med(nM.values()))} | "
                  f"{fmt(mean(a10.values()))} / {fmt(mean(b10.values()))} | {fmt(mean(a15.values()))} / {fmt(mean(b15.values()))} |")

# --- 10. GPT-6: Multi runs whose subagents wrote code vs not
md += ["", "## 10. GPT-6 / GPT-5.6 Multi: runs where subagents wrote code vs not", ""]
for g in ("PB-6", "PB-5.6-r2", "PB-5.6-r1"):
    rs = [r for r in R if r["group"] == g and r["setup"] == "Same" and not (g == "PB-5.6-r1" and r["task"] == "jsonschema")]
    for lab, sel in (("subagents wrote code", [r for r in rs if (r["child_code_share"] or 0) > 0]), ("main wrote all code", [r for r in rs if (r["child_code_share"] or 0) == 0])):
        lag = [tnz(r) - r["t_code_any"] for r in sel if r["t_code_any"] is not None]
        cf = sum((r.get("n_compile_failed") or 0) > 0 for r in sel)
        d = []
        for r in sel:
            s0 = [x for x in R if x["group"] == g and x["setup"] == "Single" and x["task"] == r["task"]]
            if s0:
                d.append((tnz(r) - tnz(s0[0]), r["s10"] - s0[0]["s10"]))
        md.append(f"- {g} {lab}: n={len(sel)}; first code -> first score median {fmt(med(lag))} (mean {fmt(mean(lag))}) min; runs with a compile_failed "
                  f"snapshot {cf}; Δ first score median {fmt(med([x[0] for x in d]))} min; Δ score@10 mean {fmt(mean([x[1] for x in d]))}")

(HERE / "out_mechanism_v1.md").write_text("\n".join(md) + "\n")
(HERE / "out_mechanism_v1.json").write_text(json.dumps(dict(summary=SUM, lang=LANG), indent=1, default=str))
cols = list(R[0].keys())
with open(HERE / "out_perrun_v1.csv", "w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=sorted({k for r in R for k in r}, key=lambda k: (k not in cols, cols.index(k) if k in cols else 0, k)))
    w.writeheader(); [w.writerow(r) for r in R]
print("\n".join(md))
