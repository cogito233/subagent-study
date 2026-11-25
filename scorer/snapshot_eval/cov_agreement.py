#!/usr/bin/env python3
"""Group official-vs-coverage-run verdict disagreements in a pb attribution.json.
Usage: cov_agreement.py <attribution.json>
"""
import collections
import json
import sys

a = json.load(open(sys.argv[1]))["tests"]
norm = {"passed": "passed", "failure": "failed", "error": "error", "not_run": "error"}
dis = collections.Counter()
ex = collections.defaultdict(list)
for k, t in a.items():
    o = norm.get(t["official"])
    c = t.get("cov_verdict")
    c2 = norm.get(c, c)
    if o != c2:
        key = (k.split("/")[0][:6], k.split("/")[1].rsplit(".", 1)[0], o, c)
        dis[key] += 1
        ex[key].append(k.split(".")[-1])
for k, v in sorted(dis.items(), key=lambda x: -x[1]):
    print(v, k, ex[k][:3])
print("total disagreements", sum(dis.values()))
