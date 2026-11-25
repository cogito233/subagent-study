#!/usr/bin/env python3
"""Replay a cell's patches (from events_full.jsonl, --with-bodies) into per-event file states,
compute line-level blame, and validate the replayed final state against the real final workspace.

Usage:
  replay_workspace.py <events_full.jsonl> <final_workspace_dir> <out_replay.json>

Replay rules (Codex `patch_apply_end.changes`):
  add    -> file := content            (every line blamed to this event)
  update -> apply unified_diff hunks   (context lines keep their blame; '+' lines blamed to this event)
            optional move_path renames the file after applying
  delete -> file removed
Hunks are located by matching the '-'/' ' lines, first at the stated position, then by searching
the whole file (tolerant to drift).  A hunk that cannot be located is recorded in `hunk_failures`
and skipped.  Shell-side writes (redirects, heredocs, rm/mv/cp) cannot be replayed; such files are
listed under `unreplayable_writes` and their blame falls back to file level (last writer event).

Output JSON:
  blame:     {path: [seq_of_introducing_event per line]}   (final replayed state)
  versions:  {path: [{seq, n_lines, sha1}]}                  (every version of every file)
  validation:{matched:[...], mismatched:[{path, replayed_lines, actual_lines, first_diff_line}],
              missing_in_replay:[...], extra_in_replay:[...]}
  per_event: {seq: {path: {plus, minus, type}}}
  hunk_failures: [{seq, path, hunk_header}]
  unreplayable_writes: {path: [seq,...]}
"""
import hashlib
import json
import os
import sys

SKIP_DIRS = (".git/", "__pycache__", ".egg-info", ".pytest_cache", ".mypy_cache", ".ruff_cache")
BINARY_EXT = (".so", ".pyc", ".o", ".png", ".jpg", ".gif", ".whl", ".gz", ".zip")


def npath(p):
    if p.startswith("/workspace/"):
        p = p[len("/workspace/"):]
    return p.lstrip("/")


def parse_hunks(diff):
    hunks = []
    cur = None
    for line in diff.splitlines():
        if line.startswith("@@"):
            # @@ -a,b +c,d @@
            try:
                mid = line.split("@@")[1].strip()
                old, new = mid.split(" ")[:2]
                a = int(old[1:].split(",")[0])
                c = int(new[1:].split(",")[0])
            except Exception:
                a, c = 1, 1
            cur = {"old_start": a, "new_start": c, "lines": [], "header": line}
            hunks.append(cur)
        elif cur is not None:
            if line.startswith("\\"):
                continue  # "\ No newline at end of file"
            if not line:
                cur["lines"].append((" ", ""))
                continue
            tag, body = line[0], line[1:]
            if tag not in " +-":
                tag, body = " ", line
            cur["lines"].append((tag, body))
    return hunks


def locate(file_lines, pattern, hint):
    """Find index in file_lines where `pattern` (list of str) matches; try hint first, then search."""
    n, m = len(file_lines), len(pattern)
    if m == 0:
        return max(0, min(hint, n))
    cands = [hint] + [hint + d for d in range(1, 40)] + [hint - d for d in range(1, 40)]
    for i in cands:
        if 0 <= i <= n - m and file_lines[i:i + m] == pattern:
            return i
    for i in range(0, n - m + 1):
        if file_lines[i:i + m] == pattern:
            return i
    # tolerant: ignore trailing whitespace
    pat = [p.rstrip() for p in pattern]
    for i in range(0, n - m + 1):
        if [x.rstrip() for x in file_lines[i:i + m]] == pat:
            return i
    return None


def apply_hunk(text_lines, blame_lines, hunk, seq):
    """Returns (ok, new_text_lines, new_blame_lines)."""
    pattern = [b for t, b in hunk["lines"] if t in " -"]
    hint = hunk["old_start"] - 1
    pos = locate(text_lines, pattern, hint)
    if pos is None:
        return False, text_lines, blame_lines
    new_t, new_b = text_lines[:pos], blame_lines[:pos]
    i = pos
    for t, b in hunk["lines"]:
        if t == " ":
            new_t.append(text_lines[i]); new_b.append(blame_lines[i]); i += 1
        elif t == "-":
            i += 1
        elif t == "+":
            new_t.append(b); new_b.append(seq)
    new_t += text_lines[i:]
    new_b += blame_lines[i:]
    return True, new_t, new_b


def sha1(lines):
    return hashlib.sha1("\n".join(lines).encode("utf-8", "replace")).hexdigest()[:12]


def replay(events):
    files = {}      # path -> list of lines
    blame = {}      # path -> list of seq
    versions = {}   # path -> [{seq, n_lines, sha1}]
    per_event = {}
    hunk_failures = []
    unreplayable = {}
    for e in sorted(events, key=lambda x: x["seq"]):
        seq = e["seq"]
        patch = e.get("patch")
        if patch:
            pe = {}
            for ch in patch:
                path, typ = npath(ch["path"]), ch["type"]
                if typ == "add":
                    lines = (ch.get("content") or "").split("\n")
                    if lines and lines[-1] == "":
                        lines = lines[:-1]
                    files[path] = lines
                    blame[path] = [seq] * len(lines)
                    pe[path] = {"type": "add", "plus": len(lines), "minus": 0}
                elif typ == "delete":
                    n = len(files.get(path, []))
                    files.pop(path, None); blame.pop(path, None)
                    pe[path] = {"type": "delete", "plus": 0, "minus": n}
                elif typ == "update":
                    if path not in files:
                        # update of a file we never saw (written by shell or pre-existing): start empty
                        files[path] = []; blame[path] = []
                        unreplayable.setdefault(path, []).append(seq)
                    t_lines, b_lines = files[path], blame[path]
                    plus = minus = 0
                    for h in parse_hunks(ch.get("unified_diff") or ""):
                        ok, t_lines, b_lines = apply_hunk(t_lines, b_lines, h, seq)
                        if not ok:
                            hunk_failures.append({"seq": seq, "path": path, "hunk": h["header"]})
                            continue
                        plus += sum(1 for t, _ in h["lines"] if t == "+")
                        minus += sum(1 for t, _ in h["lines"] if t == "-")
                    files[path], blame[path] = t_lines, b_lines
                    pe[path] = {"type": "update", "plus": plus, "minus": minus}
                    mv = npath(ch["move_path"]) if ch.get("move_path") else None
                    if mv:
                        files[mv] = files.pop(path); blame[mv] = blame.pop(path)
                        pe[path]["move_path"] = mv
                        path = mv
                versions.setdefault(path, []).append({"seq": seq, "n_lines": len(files.get(path, [])), "sha1": sha1(files.get(path, []))})
            per_event[seq] = pe
        else:
            # shell writes we cannot replay
            for p in e.get("writes", []):
                if e["kind"] == "call":
                    unreplayable.setdefault(p, []).append(seq)
    return files, blame, versions, per_event, hunk_failures, unreplayable


def realign_blame(files, blame, ws, mismatched, last_writer):
    """For files whose replayed text differs from the final workspace (shell-side rewrites, formatters,
    failed hunks), re-index blame onto the ACTUAL final lines: lines that difflib matches to a replayed line keep
    that line's blame; the rest get the file's last writer (seq) and are counted in `realigned_unknown`."""
    import difflib
    info = {}
    for m in mismatched:
        p = m["path"]
        try:
            with open(os.path.join(ws, p), encoding="utf-8") as fh:
                a = fh.read().split("\n")
            if a and a[-1] == "":
                a = a[:-1]
        except Exception:
            continue
        r = files.get(p, [])
        rb = blame.get(p, [])
        nb = [None] * len(a)
        sm = difflib.SequenceMatcher(a=r, b=a, autojunk=False)
        for i, j, n in sm.get_matching_blocks():
            for k in range(n):
                if i + k < len(rb):
                    nb[j + k] = rb[i + k]
        lw = last_writer.get(p)
        unknown = sum(1 for x in nb if x is None)
        nb = [x if x is not None else lw for x in nb]
        blame[p] = nb
        files[p] = a
        info[p] = {"realigned_unknown": unknown, "actual_lines": len(a), "last_writer": lw}
    return info


def validate(files, ws):
    matched, mismatched, missing, extra = [], [], [], []
    actual = {}
    for root, _, fs in os.walk(ws):
        for f in fs:
            rel = os.path.relpath(os.path.join(root, f), ws)
            if any(sd in "/" + rel + "/" for sd in SKIP_DIRS) or rel.endswith(BINARY_EXT):
                continue
            try:
                with open(os.path.join(root, f), encoding="utf-8") as fh:
                    actual[rel] = fh.read().split("\n")
                    if actual[rel] and actual[rel][-1] == "":
                        actual[rel] = actual[rel][:-1]
            except Exception:
                continue
    for p, lines in files.items():
        if p not in actual:
            extra.append(p)
            continue
        a = actual[p]
        if a == lines:
            matched.append(p)
        else:
            fd = next((i + 1 for i, (x, y) in enumerate(zip(a, lines)) if x != y), min(len(a), len(lines)) + 1)
            mismatched.append({"path": p, "replayed_lines": len(lines), "actual_lines": len(a), "first_diff_line": fd,
                               "same_ignoring_ws": [x.rstrip() for x in a] == [x.rstrip() for x in lines]})
    for p in actual:
        if p not in files:
            missing.append(p)
    return {"matched": sorted(matched), "mismatched": mismatched, "missing_in_replay": sorted(missing), "extra_in_replay": sorted(extra)}


def main():
    ev_path, ws, out = sys.argv[1], sys.argv[2], sys.argv[3]
    events = [json.loads(l) for l in open(ev_path) if l.strip()]
    files, blame, versions, per_event, hunk_failures, unreplayable = replay(events)
    val = validate(files, ws)
    # file-level blame fallback for files that exist in the workspace but were never replayed
    last_writer = {}
    for e in sorted(events, key=lambda x: x["seq"]):
        for p in e.get("writes", []):
            last_writer[p] = e["seq"]
    fallback = {}
    for p in val["missing_in_replay"]:
        if p in last_writer:
            fallback[p] = last_writer[p]
    realigned = realign_blame(files, blame, ws, val["mismatched"], last_writer)
    res = {"blame": blame, "versions": versions, "validation": val, "per_event": per_event,
           "hunk_failures": hunk_failures, "unreplayable_writes": unreplayable, "file_level_fallback": fallback,
           "realigned": realigned,
           "final_files": {p: len(v) for p, v in files.items()}}
    with open(out, "w") as fh:
        json.dump(res, fh, ensure_ascii=False)
    v = val
    print(f"replayed {len(files)} files; matched {len(v['matched'])}, mismatched {len(v['mismatched'])}, "
          f"missing {len(v['missing_in_replay'])}, extra {len(v['extra_in_replay'])}; hunk failures {len(hunk_failures)}; "
          f"unreplayable writes {len(unreplayable)}", file=sys.stderr)
    for m in v["mismatched"]:
        print("  MISMATCH", m, "-> realigned", realigned.get(m["path"]), file=sys.stderr)
    if v["missing_in_replay"]:
        print("  missing:", v["missing_in_replay"], file=sys.stderr)


if __name__ == "__main__":
    main()
