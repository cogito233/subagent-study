"""A(iv) detail: the test modules (feature areas) behind the continued session's new passes against the seed at 3 h and at
12 h, and how many modules had no passing test at the seed (a new feature rather than more cases of a known one)."""
import json, collections, sys
sys.argv = ["x"]
import build_runs as B
import analyze as A  # reuses R, SRC, seed vectors (prints its tables again)
K = json.load(open(B.HERE / "keys.json"))
mod = lambda k: k.split("/", 1)[1].rsplit(".", 1)[0]
res = {}
for g, t in A.PAN:
    cell, ck = A.SRC[(g, t)]; sv = B.score(cell, t, ck)[1]
    seedmods = collections.Counter(mod(K[t][i]) for i, c in enumerate(sv) if c == "P")
    for arm in ("same", "clr"):
        for i, r in enumerate(A.R[(g, t, arm)]):
            for h in (3, 12):
                v = A.cur_at(r, h)["vec"]
                new = [mod(K[t][j]) for j in range(len(v)) if sv[j] != "P" and v[j] == "P"]
                c = collections.Counter(new)
                newmods = sum(n for m, n in c.items() if seedmods[m] == 0)
                res[f"{g}|{t}|{arm}|{i}|{h}"] = dict(n=len(new), modules=len(c), in_modules_without_seed_pass=newmods, top=c.most_common(4))
                print(f"{g} {t:5s} {arm:4s} run{i+1} {h:>2}h new passes {len(new):4d} in {len(c):3d} modules; {newmods} in modules with no pass at seed; top {c.most_common(3)}")
json.dump(res, open(B.HERE / "features_out.json", "w"), indent=1)
