#!/usr/bin/env python3
"""Fallback event parser: `codex exec --json` stream (Harbor's agent/codex.txt) -> events_full.jsonl.

Used when the native rollout (`$CODEX_HOME/sessions/**/rollout-*.jsonl`) was lost, e.g. a
deadline-killed container whose /tmp/codex-home was never copied out. The stream has
commands, aggregated outputs, agent messages and file-change PATHS (no contents, no
timestamps, no tokens, no reasoning). Single thread only (main). Same schema as
parse_codex_rollout.py so build_graph / episodes / render_v2 accept it; patches carry
`patch_ops` (kind, path) but no `patch` bodies, so replay_workspace cannot rebuild files
from these events — line blame must come from git checkpoints instead.

Usage: parse_codex_exec_json.py <codex.txt> <out.jsonl> --cell-id ID [--workspace DIR] [--profile programbench]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import parse_codex_rollout as P  # noqa: E402

OUT_LIMIT = 6000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("codex_txt")
    ap.add_argument("out")
    ap.add_argument("--cell-id", required=True)
    ap.add_argument("--workspace", default=None, help="final workspace dir (for implicit reads)")
    ap.add_argument("--profile", default="programbench", choices=["nl2repo", "programbench"])
    a = ap.parse_args()
    P.PROFILE = a.profile
    P.WITH_BODIES = True
    workspace_files = []
    if a.workspace and os.path.isdir(a.workspace):
        for root, _, files in os.walk(a.workspace):
            for f in files:
                rel = os.path.relpath(os.path.join(root, f), a.workspace)
                if not rel.startswith(".git/"):
                    workspace_files.append(rel)
    events = []
    seq = 0
    n_msg = 0
    started = {}
    thread_id = None
    for line in open(a.codex_txt, errors="replace"):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            o = json.loads(line)
        except json.JSONDecodeError:
            continue
        typ = o.get("type")
        if typ == "thread.started":
            thread_id = o.get("thread_id")
            continue
        it = o.get("item") or {}
        itype = it.get("type")
        if typ == "item.started":
            started[it.get("id")] = it
            continue
        if typ != "item.completed":
            continue
        seq += 1
        base = {"cell": a.cell_id, "actor": "main", "parent_actor": None, "t": None, "seq": seq,
                "thread_id": thread_id, "n_think_before": 0}
        if itype == "agent_message":
            txt = it.get("text") or ""
            n_msg += 1
            events.append({**base, "kind": "msg", "action_class": "OTHER", "cmd_head": "say",
                           "n_chars": len(txt), "reads": [], "writes": [], "status": "ok", "msg_text": txt})
        elif itype == "command_execution":
            cmd = it.get("command") or ""
            # strip the `/bin/bash -lc "..."` wrapper
            m = re.match(r"^/bin/bash -lc (.*)$", cmd, re.S)
            inner = m.group(1) if m else cmd
            if len(inner) >= 2 and inner[0] == inner[-1] and inner[0] in "\"'":
                inner = inner[1:-1]
            inner = inner.replace('"\'"\'', "'")
            cmds = [inner]
            rs, ws = set(), set()
            clss, heads = [], []
            opaque = implicit = False
            for c in cmds:
                c_cls, c_r, c_w, c_o, c_i = P.classify_cmd(c)
                clss.append(c_cls); rs.update(c_r); ws.update(c_w)
                opaque = opaque or c_o; implicit = implicit or c_i
                segs = P.split_segments(c)
                heads.append(P.seg_head(segs[0]) if segs else "")
            prio = ["TEST", "BUILD", "EDIT", "EXEC_OWN", "PROBE_GOLD", "READ", "WAIT", "OTHER"]
            cls = next((c for c in prio if c in clss), "OTHER")
            reads, writes = sorted(rs), sorted(ws)
            if implicit and a.profile == "programbench":
                reads = sorted(set(reads) | {f for f in workspace_files if f.endswith(P.PB_SOURCE_GLOBS) and "/" not in f})
            out = it.get("aggregated_output") or ""
            rc = it.get("exit_code")
            events.append({**base, "kind": "call", "action_class": cls, "tool_fns": ["exec"],
                           "cmd_head": heads[0] if heads else "", "cmd_heads": heads, "n_cmds": 1,
                           "n_chars": len(cmd), "reads": reads, "writes": writes, "patch_ops": [],
                           "opaque_write": opaque, "implicit_reads": implicit, "tool_call_id": it.get("id"),
                           "status": "ok" if rc in (0, None) else f"exit:{rc}", "exit_code": rc,
                           "cmd_text": cmds, "out_text": out[:OUT_LIMIT], "out_chars": len(out)})
        elif itype == "file_change":
            changes = it.get("changes") or []
            opmap = {"add": "A", "update": "M", "delete": "D"}
            ops = [(opmap.get(ch.get("kind"), "M"), P.norm_path(ch.get("path")) or ch.get("path")) for ch in changes]
            events.append({**base, "kind": "call", "action_class": "EDIT", "tool_fns": ["apply_patch"],
                           "cmd_head": "apply_patch", "cmd_heads": ["apply_patch"], "n_cmds": 0, "n_chars": 0,
                           "reads": [], "writes": sorted({f for _, f in ops}), "patch_ops": ops,
                           "opaque_write": False, "implicit_reads": False, "tool_call_id": it.get("id"),
                           "status": "ok" if it.get("status") == "completed" else it.get("status"),
                           "patch_ok": it.get("status") == "completed",
                           "patch": [{"path": f, "type": {"A": "add", "M": "update", "D": "delete"}[k],
                                      "plus": None, "minus": None, "content": None, "unified_diff": None} for k, f in ops],
                           "no_patch_body": True})
        else:
            seq -= 1
    with open(a.out, "w") as fh:
        for e in events:
            fh.write(json.dumps(e, ensure_ascii=False) + "\n")
    from collections import Counter
    print(f"{a.cell_id}: {len(events)} events; " + ", ".join(f"{k}={v}" for k, v in Counter(e['action_class'] for e in events).most_common()), file=sys.stderr)
    print("NOTE: exec --json stream: no timestamps, no patch bodies, no tokens, no reasoning; single thread.", file=sys.stderr)


if __name__ == "__main__":
    main()
