#!/usr/bin/env python3
"""Timing facts for one or more events_full.jsonl (wall span, per-actor windows, spawn/return minutes)."""
import json
import sys
from datetime import datetime


def p(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


for path in sys.argv[1:]:
    ev = [json.loads(l) for l in open(path) if l.strip()]
    ts = [e["t"] for e in ev if e.get("t")]
    t0 = p(min(ts))
    m = lambda s: round((p(s) - t0).total_seconds() / 60, 1)
    print(path, "span min", m(max(ts)))
    for a in sorted({e["actor"] for e in ev}):
        at = [e["t"] for e in ev if e["actor"] == a and e.get("t")]
        n = sum(1 for e in ev if e["actor"] == a and e["kind"] == "call")
        tok_in = sum((e.get("tok_in") or 0) for e in ev if e["actor"] == a)
        tok_out = sum((e.get("tok_out") or 0) for e in ev if e["actor"] == a)
        print("  ", a, "calls", n, f"+{m(min(at))}..+{m(max(at))} min", "tok_in/out", tok_in, tok_out)
    print("  spawns", [(e["seq"], e.get("task_name"), m(e["t"])) for e in ev if e["kind"] == "spawn"])
    print("  returns", [(e["seq"], e.get("from_actor"), m(e["t"])) for e in ev if e["kind"] == "child_return"])
    fe = [e for e in ev if e["actor"] == "main" and e.get("patch")]
    if fe:
        print("  first main patch seq", fe[0]["seq"], f"+{m(fe[0]['t'])} min", "last patch", fe[-1]["seq"], f"+{m(fe[-1]['t'])} min")
