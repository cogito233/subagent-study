#!/usr/bin/env python3
"""Hidden-test flips by feature (features_delta.json primary) between the plateau seed (-0049, 776/949) and snapshots
in the first 1.5 h after the switch, for the continued session and the two fresh sessions."""
import json, os, glob, collections, sys
SCR = os.path.dirname(os.path.abspath(__file__))
ROOT = "<REPO>"
F = json.load(open(os.path.join(ROOT, "artifacts/traj/out/checkcov_1001/features_delta.json")))
def load(run, cid):
    p = os.path.join(SCR, run, "instances/dandavison__delta.acd758f/evaluations_direct", cid, "verifier/programbench_eval.json")
    if not os.path.exists(p):
        r = os.path.join(SCR, run, "instances/dandavison__delta.acd758f/evaluations_direct", cid, "result.json")
        if os.path.exists(r):
            j = json.load(open(r));
            if j.get("dedup_of"): return load(run, j["dedup_of"])
        return None
    d = json.load(open(p)); st = {}
    for t in d["test_results"]:
        n = t['name'][5:] if t['name'].startswith('eval.') else t['name']
        k = f"{t['branch']}/{n}"
        if k not in F: continue
        if t["status"] != "passed": st[k] = False
        elif k not in st: st[k] = True
    for k in F: st.setdefault(k, False)
    return st
SAME = "solo/gpt-6.1-sol/g61rq3-single-r1-20261013"
seed = load(SAME, "s01-t029403-0049")
print("seed passed", sum(seed.values()), "of", len(seed), "features mapped", sum(k in F for k in seed))
fails = [k for k, v in seed.items() if not v]
fc = collections.Counter(F[k]["primary"] if k in F else "?" for k in fails)
print("seed failures by feature:", fc.most_common(25))
out = {"seed_fail_by_feature": dict(fc)}
for name, run, cids in [("same", SAME, ["s01-t032403-0054", "s01-t033003-0055", "s01-t035403-0059", "s01-t040804-0068", "s01-t051004-0085"]),
                        ("fresh1", "branch-solo/gpt-6.1-sol/s2-delta-1-s1-20261014", ["s01-t001800-0003", "s01-t003600-0006", "s01-t005400-0009", "s01-t010201-0017"]),
                        ("fresh2", "branch-solo/gpt-6.1-sol/s2-delta-2-s1-20261014", ["s01-t001800-0003", "s01-t003600-0006", "s01-t005400-0009", "s01-t010201-0017"])]:
    for cid in cids:
        s = load(run, cid)
        if s is None:
            print(name, cid, "missing"); continue
        gain = [k for k in s if s[k] and not seed.get(k)]
        loss = [k for k in s if not s[k] and seed.get(k)]
        g = collections.Counter(F[k]["primary"] if k in F else "?" for k in gain)
        l = collections.Counter(F[k]["primary"] if k in F else "?" for k in loss)
        print(f"{name} {cid}: passed {sum(s.values())} gain {len(gain)} loss {len(loss)}\n   gain {g.most_common()}\n   loss {l.most_common()}")
        out[f"{name}|{cid}"] = dict(passed=sum(s.values()), gain=sorted(gain), loss=sorted(loss), gain_by_feature=dict(g), loss_by_feature=dict(l))
json.dump(out, open(os.path.join(SCR, "out", "flips.json"), "w"), indent=1)
