"""App. C 'Equal cost and the early lead' readings for NL2Repo from a fig2 inputs json (Single / Weaker / Same-xhigh)."""
import json, sys
d = json.load(open(sys.argv[1])); A = d["arms"]; S, W, X = A["Single"], A["Weaker"], A["Same-xhigh"]
def runs(name, a, b, grid):
    xs = a[grid]["x"]; ya = a[grid]["y"]; yb = b[grid]["y"]
    lead = [(x, round(p - q, 2)) for x, p, q in zip(xs, ya, yb)]
    return lead
print("target80", round(d["target80"], 2), {k: (A[k]["reach80_min"], A[k]["reach80_usd"]) for k in A})
for nm, other in (("Weaker", W), ("Same", X)):
    L = runs(nm, S, other, "cost")
    print(nm, "cost: Single-minus-other at $:", [(x, v) for x, v in L if x in (0.25,) or (0.5 <= x <= 8)][::3])
    neg = [x for x, v in L if v < 0 and 0.3 <= x <= 20]; print("  other ahead at $", neg[:3], "...", neg[-3:] if neg else None, "n", len(neg))
    T = runs(nm, S, other, "time")
    negt = [x for x, v in T if v < 0 and x <= 120]; print("  other ahead (time) at min", negt[:40])
