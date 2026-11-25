#!/usr/bin/env python3
"""Compact text dump of an events_full.jsonl (one actor or all) for reading/annotation.
Usage: dump_events.py <events_full.jsonl> [actor|all] [max_cmd_chars] [max_out_chars]
"""
import json
import sys

ev = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
actor = sys.argv[2] if len(sys.argv) > 2 else "main"
mc = int(sys.argv[3]) if len(sys.argv) > 3 else 400
mo = int(sys.argv[4]) if len(sys.argv) > 4 else 300
for e in ev:
    if actor != "all" and e["actor"] != actor:
        continue
    k = e["kind"]
    tag = f"#{e['seq']} {e['actor']}"
    if k == "call":
        ct = e.get("cmd_text") or ""; cmd = (" ;; ".join(ct) if isinstance(ct, list) else ct).replace("\n", "⏎")[:mc]
        ot = e.get("out_text") or ""; out = (" ;; ".join(map(str, ot)) if isinstance(ot, list) else str(ot)).replace("\n", "⏎")[:mo]
        patch = e.get("patch")
        ps = ""
        if patch:
            ps = " PATCH:" + json.dumps([(c.get("path"), c.get("type"), c.get("plus"), c.get("minus")) for c in patch])
        print(f"{tag} {e['action_class']} [{e.get('status')}] {cmd}{ps}\n    OUT: {out}")
    elif k == "msg":
        print(f"{tag} MSG: {(e.get('msg_text') or '')[:800]}")
    elif k == "spawn":
        print(f"{tag} SPAWN {e.get('task_name')}")
    elif k == "child_return":
        print(f"{tag} RETURN from {e.get('from_actor')} ({e.get('n_chars')} chars)\n    {(e.get('report_text') or '')[:3000]}")
    else:
        print(f"{tag} {k}")
