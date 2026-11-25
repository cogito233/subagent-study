"""B: 1 h margin against a pooled rerun SD (best-so-far). Each arm with two runs gives var = (r1 - r2)^2 / 2; pooled over the
nine such arms, with and without GPT-6.1 delta's chain (the one large spread). SE of a difference of means = sd*sqrt(1/n1+1/n2)."""
import json, math
from pathlib import Path
O = json.load(open(Path(__file__).resolve().parent / "audit_out.json"))
rr = O["rerun"]
def sd(keys): return math.sqrt(sum(rr[k]["bsf"] ** 2 / 2 for k in keys) / len(keys))
allk = list(rr); sd_all = sd(allk); sd_ex = sd([k for k in allk if k != "6.1|delta|clr"])
print(f"pooled rerun SD at 1 h (bsf): all 9 arms {sd_all:.2f} points; without 6.1 delta chain {sd_ex:.2f}")
res = {}
for p, v in O["verdict_1h"].items():
    se = lambda s: s * math.sqrt(1 / v["n_same"] + 1 / v["n_fresh"])
    res[p] = dict(margin=v["margin_bsf"], two_se_all=2 * se(sd_all), two_se_ex=2 * se(sd_ex))
    print(f"{p:10s} margin {v['margin_bsf']:+.2f}  2SE(all) {2*se(sd_all):.2f} -> {v['margin_bsf'] > 2*se(sd_all)}  2SE(ex) {2*se(sd_ex):.2f} -> {v['margin_bsf'] > 2*se(sd_ex)}")
json.dump(dict(sd_all=sd_all, sd_ex=sd_ex, panels=res), open(Path(__file__).resolve().parent / "pooled_se_out.json", "w"), indent=1)
