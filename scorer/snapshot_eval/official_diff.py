#!/usr/bin/env python3
"""Print official per-test differences between two (or three) ProgramBench cells.
Usage: official_diff.py <eval.json A> <eval.json B> [<eval.json C>]
"""
import json
import sys


def load(p):
    d = json.load(open(p))
    return {f"{t['branch']}/{t['name']}": t["status"] for t in d["test_results"]}, d


M, md = load(sys.argv[1])
S, sd = load(sys.argv[2])
print("common", len(set(M) & set(S)), "onlyA", len(set(M) - set(S)), "onlyB", len(set(S) - set(M)))
om = sorted(k for k in M if M[k] != "passed" and S.get(k) == "passed")
os_ = sorted(k for k in S if S[k] != "passed" and M.get(k) == "passed")
both = sorted(k for k in M if M[k] != "passed" and S.get(k) not in ("passed", None))
print("A fails, B passes:", len(om)); print("\n".join("  " + k for k in om))
print("B fails, A passes:", len(os_)); print("\n".join("  " + k for k in os_))
print("both fail:", len(both)); print("\n".join("  " + k for k in both))
print("A only tests:", sorted(set(M) - set(S)))
print("B only tests:", sorted(set(S) - set(M)))
print("errors A", md.get("error_code"), md.get("test_branch_errors"))
print("errors B", sd.get("error_code"), sd.get("test_branch_errors"))
if len(sys.argv) > 3:
    G, gd = load(sys.argv[3])
    print("C fails:", sorted(k for k in G if G[k] != "passed"))
