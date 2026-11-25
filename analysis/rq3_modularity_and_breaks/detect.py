#!/usr/bin/env python3
"""Local: break episodes and lost-for-good tests per cell, from pass-1 outputs (out1/*.json.gz).
Rules (same as breakage_20261019/analyze.py and the paper's RQ3 text):
  valid snapshot: drop verifier_timeout / no verdict; build errors (compile_failed, missing_compile_sh, not_installable)
     count as all tests failing; not_run (U) keeps the test's last verdict (hang correction).
  episode: at snapshot i -> i+1 a set D of >= 5 tests goes pass -> not pass and >= 5 of D still do not pass at i+2.
     transient if >= half of the still-failing tests pass again later; lasting otherwise.
  lost-for-good test (lost2): passes in 2 consecutive valid snapshots, does not pass in the final one; its break
     interval is the last pass -> not-pass transition.
  A drop into the final snapshot is a lasting break (flag final_drop).
Output: episodes.json (one record per break interval, with the tests and the episode type)."""
import json, gzip, glob, os, collections
H = os.path.dirname(os.path.abspath(__file__))
INFRA = {"verifier_timeout"}
BUILD = {"compile_failed", "missing_compile_sh", "not_installable"}

def valid(r):
    n = len(r["keys"]); last = ["F"] * n; out = []
    for s in r["snaps"]:
        if s["err"] in INFRA: continue
        if s["vec"] is None:
            if s["err"] in BUILD: last = ["F"] * n; out.append((s, frozenset()))
            continue
        v = "F" * n if s["err"] in BUILD else s["vec"]
        last = [last[i] if ch == "U" else ch for i, ch in enumerate(v)]
        out.append((s, frozenset(i for i, ch in enumerate(last) if ch == "P")))
    return out

def episodes(r):
    vs = valid(r); eps = []
    if len(vs) < 3: return eps, vs
    finalP = vs[-1][1]
    for i in range(len(vs) - 1):
        D = vs[i][1] - vs[i + 1][1]
        if len(D) < 5: continue
        if i + 2 < len(vs):
            still = D - vs[i + 2][1]
            if len(still) < 5: continue
            later = set().union(*[x[1] for x in vs[i + 2:]]) if i + 2 < len(vs) else set()
            back = {t for t in still if any(t in x[1] for x in vs[i + 3:])}
            typ = "transient" if len(back) >= len(still) / 2 else "lasting"
            rec = None; rec_a = rec_b = None
            if typ == "transient":
                for j in range(i + 3, len(vs)):
                    if len(still & vs[j][1]) >= len(still) / 2: rec = vs[j][0]["min"]; rec_a = vs[j - 1][0]["ck"]; rec_b = vs[j][0]["ck"]; rec_amin = vs[j - 1][0]["min"]; break
            eps.append(dict(kind="episode", typ=typ, a=vs[i][0]["ck"], b=vs[i + 1][0]["ck"], amin=vs[i][0]["min"], bmin=vs[i + 1][0]["min"],
                            berr=vs[i + 1][0]["err"], D=sorted(D), still=sorted(still), back=sorted(back), rec_min=rec, rec_a=rec_a, rec_b=rec_b, rec_amin=(rec_amin if rec_a else None), final_drop=False,
                            gain=sorted(vs[i + 1][1] - vs[i][1])))
        else:
            eps.append(dict(kind="episode", typ="lasting", a=vs[i][0]["ck"], b=vs[i + 1][0]["ck"], amin=vs[i][0]["min"], bmin=vs[i + 1][0]["min"],
                            berr=vs[i + 1][0]["err"], D=sorted(D), still=sorted(D), back=[], rec_min=None, final_drop=True, gain=sorted(vs[i + 1][1] - vs[i][1])))
    # lost-for-good tests (lost2) grouped by their last break interval
    two = set()
    for i in range(len(vs) - 1): two |= vs[i][1] & vs[i + 1][1]
    lost = two - finalP
    grp = collections.defaultdict(list)
    for t in lost:
        for i in range(len(vs) - 1, 0, -1):
            if t in vs[i - 1][1] and t not in vs[i][1]: grp[i - 1].append(t); break
    lostg = []
    for i, ts in sorted(grp.items()):
        lostg.append(dict(kind="lost", a=vs[i][0]["ck"], b=vs[i + 1][0]["ck"], amin=vs[i][0]["min"], bmin=vs[i + 1][0]["min"], berr=vs[i + 1][0]["err"],
                          D=sorted(ts), gain=sorted(vs[i + 1][1] - vs[i][1])))
    return eps + lostg, vs

if __name__ == "__main__":
    allr = []
    CR = {c["path"]: c["role"] for c in json.load(open(f"{H}/cells.json"))}
    for f in sorted(glob.glob(f"{H}/out1/*.json.gz")):
        r = json.load(gzip.open(f))
        r["threads_role"] = r["role"]; r["role"] = CR[r["path"]]
        if r.get("error"): print("ERR", f, r["error"]); continue
        eps, vs = episodes(r)
        hrs = (vs[-1][0]["min"] - vs[0][0]["min"]) / 60 if vs else 0
        tag = os.path.basename(f)[:-8]
        for e in eps: e.update(tag=tag, gen=r["gen"], setup=r["setup"], task=r["task"], role=r["role"], path=r["path"])
        allr += eps
        ne = sum(1 for e in eps if e["kind"] == "episode"); nt = sum(1 for e in eps if e["kind"] == "episode" and e["typ"] == "transient")
        nl = sum(len(e["D"]) for e in eps if e["kind"] == "lost")
        print(f"{r['gen']:4} {r['setup']:16} {r['task']:12} {r['role']:7} {hrs:5.1f}h snaps={len(vs):3} episodes={ne} transient={nt} lost2={nl} lost_groups={sum(1 for e in eps if e['kind']=='lost')}")
    json.dump(allr, open(f"{H}/episodes.json", "w"))
