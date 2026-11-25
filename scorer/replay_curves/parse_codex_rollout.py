#!/usr/bin/env python3
"""Parse a Codex (0.147) native cell's rollout files into an events.jsonl.

One row per event.  Default output is body-free (paths, counts, command heads, classes,
ids).  With --with-bodies (local analysis only) it also keeps command text, tool output
(truncated), assistant messages, child reports, reasoning summaries and patch contents.

Usage:
  parse_codex_rollout.py <cell_dir> <out_events.jsonl> [--cell-id NAME]

<cell_dir> is the trial directory that contains agent/sessions/**/rollout-*.jsonl
and artifacts/workspace/.

Codex subagent rollouts are *forks* of the parent: the file starts with a copy of
the parent's history up to the fork point (session_meta of the parent, the
parent's user_message, ...).  The child's own records start after its
`thread_settings_applied` event; everything before that is dropped.
"""
import argparse
import glob
import json
import os
import re
import sys
from collections import Counter

READ_HEADS = {"sed", "cat", "head", "tail", "less", "more", "grep", "rg", "find", "ls",
              "wc", "awk", "diff", "stat", "tree", "file", "which", "command", "type",
              "printf", "echo", "true", "false", "pwd", "env", "sort", "uniq", "cut",
              "xargs", "realpath", "basename", "dirname", "nl", "od", "strings", "du",
              "git", "test", "[", "python-config", "python3-config", "cmp", "md5sum",
              "sha256sum", "readlink", "date", "id", "uname"}
TEST_RE = re.compile(r"(^|\s)(pytest|py\.test|tox|unittest|nox)(\s|$)|-m\s+pytest|-m\s+unittest")
BUILD_RE = re.compile(r"pip\s+(install|wheel|download)|-m\s+pip|-m\s+build|setup\.py\s+(build|bdist|sdist|develop|install)|(^|\s)(make|gcc|cc|clang|cython|meson|ninja|cmake)(\s|$)|py_compile|compileall|build_ext")
PY_RE = re.compile(r"(^|\s)(python3?|python3\.\d+)(\s|$)")
WAIT_RE = re.compile(r"(^|\s)sleep\s+\d")
WRITE_HEADS = {"rm", "mkdir", "mv", "cp", "touch", "chmod", "tee", "ln", "rmdir", "install"}
PATH_RE = re.compile(r"(?<![\w@])(/workspace/[\w./+-]+|(?:\./)?(?:src|tests|docs|benchmarks|requirements|\.devcontainer|\.github)/[\w./+-]+|[\w-]+\.(?:py|md|rst|toml|txt|cfg|ini|c|h|pyx|pyi|in|yml|yaml|json|sh|cfg|lock|typed))(?![\w./+-])")
IMPORT_RE = re.compile(r"(import\s+markupsafe|from\s+markupsafe)")  # replaced at runtime by detect_packages()
PACKAGES = {}   # import name -> workspace dir prefix, e.g. {"markupsafe": "src/markupsafe/", "patterns": "patterns/"}
SKIP_PATH_PREFIX = ("/tmp", "/root", "/usr", "/etc", "/proc", "/dev", "/opt", "/var", "/home")
WITH_BODIES = False          # --with-bodies: keep command/output/message/report/patch text (local analysis only)
OUT_TEXT_LIMIT = 6000

# --- task profiles (additive; default keeps the NL2Repo/markupsafe behaviour) -------------------
# programbench: the gold binary is ./executable (observation only); the agent's own build is
# ./candidate* (Go) or the script it installs as executable (Python).  Extra classes/regexes:
PROFILE = "nl2repo"
PB_GOLD_RE = re.compile(r"(^|[\s;&|(])\./executable(\s|$)")
PB_OWN_RE = re.compile(r"(^|[\s;&|(])(\./candidate[\w.-]*|\./curlie(\.py)?|python3?\s+(\./)?curlie\.py|go\s+run\b|\./main\b)")
PB_TEST_RE = re.compile(r"(^|\s)go\s+test\b|(^|\s)cargo\s+test\b")
PB_BUILD_RE = re.compile(r"(^|\s)go\s+(build|mod|vet|fmt|install)\b|(^|\s)gofmt\b|(^|\s)(sh|bash|\./)?\s*compile\.sh\b|cargo\s+build\b")
PB_PATH_RE = re.compile(r"(?<![\w@])((?:\./)?[\w./+-]+\.(?:go|mod|sum|py|sh|md|txt|json))(?![\w./+-])")
PB_SOURCE_GLOBS = (".go", "curlie.py", "go.mod")


def set_profile(name):
    global PROFILE
    PROFILE = name


def diff_counts(ch):
    """(+lines, -lines) for one patch_apply_end change entry."""
    t = ch.get("type")
    if t == "add":
        return len((ch.get("content") or "").splitlines()), 0
    if t == "delete":
        return 0, None
    d = ch.get("unified_diff") or ""
    plus = sum(1 for l in d.splitlines() if l.startswith("+") and not l.startswith("+++"))
    minus = sum(1 for l in d.splitlines() if l.startswith("-") and not l.startswith("---"))
    return plus, minus


def detect_packages(ws_files):
    """Importable top-level packages in the final workspace: dirs with __init__.py at root or under src/,
    excluding tests/docs/examples. Returns {import_name: dir_prefix}. Used for implicit reads on `import X`."""
    pk = {}
    for f in ws_files:
        parts = f.split("/")
        if parts[-1] != "__init__.py":
            continue
        if len(parts) == 2 and parts[0] not in ("tests", "test", "docs", "examples", "benchmarks", "scripts"):
            pk[parts[0]] = parts[0] + "/"
        elif len(parts) == 3 and parts[0] == "src":
            pk[parts[1]] = "src/" + parts[1] + "/"
    return pk


def set_packages(pk):
    global PACKAGES, IMPORT_RE
    PACKAGES = pk
    if pk:
        names = "|".join(re.escape(n) for n in sorted(pk, key=len, reverse=True))
        IMPORT_RE = re.compile(r"(?:^|[\s;(])(?:import\s+(?:%s)(?:[\s.,;]|$)|from\s+(?:%s)(?:[\s.]|$))" % (names, names))
    else:
        IMPORT_RE = re.compile(r"(?!x)x")


def norm_path(p):
    p = p.strip().strip("'\"`")
    if p.startswith(SKIP_PATH_PREFIX):
        return None
    if p.startswith("/workspace/"):
        p = p[len("/workspace/"):]
    elif p.startswith("/workspace"):
        p = p[len("/workspace"):].lstrip("/")
    if p.startswith("./"):
        p = p[2:]
    p = p.rstrip("/")
    if not p or p.startswith("/") or ".." in p:
        return None
    # drop obviously-not-a-file tokens
    if p in ("setup.py",) or p.endswith((".py", ".md", ".rst", ".toml", ".txt", ".cfg", ".ini", ".c", ".h", ".pyx", ".pyi", ".in", ".yml", ".yaml", ".json", ".sh", ".lock", ".typed")) or "/" in p:
        return p
    if PROFILE == "programbench" and (p.endswith((".go", ".mod", ".sum")) or p in ("candidate", "compile.sh")):
        return p
    return None


def js_string_at(s, i):
    """Parse a JS string literal starting at s[i] (quote char).  Returns (value, end_index)."""
    q = s[i]
    assert q in "\"'`"
    j = i + 1
    out = []
    while j < len(s):
        c = s[j]
        if c == "\\" and j + 1 < len(s):
            nxt = s[j + 1]
            if nxt == "n":
                out.append("\n")
            elif nxt == "t":
                out.append("\t")
            elif nxt == "\\":
                out.append("\\")
            elif nxt in "\"'`":
                out.append(nxt)
            else:
                out.append(nxt)
            j += 2
            continue
        if c == q:
            return "".join(out), j + 1
        out.append(c)
        j += 1
    return "".join(out), j


def extract_cmds(inp):
    """Return list of shell command strings from a Codex exec input (tools.exec_command calls)."""
    cmds = []
    for m in re.finditer(r"exec_command\(\s*\{", inp):
        k = m.end()
        # find cmd key
        mk = re.compile(r"[\"']?cmd[\"']?\s*:\s*").search(inp, k)
        if not mk:
            continue
        i = mk.end()
        if i < len(inp) and inp[i] in "\"'`":
            v, _ = js_string_at(inp, i)
            cmds.append(v)
    return cmds


def split_segments(cmd):
    # split on newlines, &&, ||, ;, |
    parts = re.split(r"\n|&&|\|\||;|\|", cmd)
    return [p.strip() for p in parts if p.strip()]


def seg_head(seg):
    seg = re.sub(r"\$\([^)]*\)", "", seg)  # drop $(...) substitutions
    toks = seg.split()
    while toks and (re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0]) or toks[0].startswith(("-", ")", "(", "{", "}"))):
        toks = toks[1:]
    if not toks:
        return ""
    h = toks[0]
    if h in ("sudo", "exec", "time", "nohup"):
        h = toks[1] if len(toks) > 1 else h
    return os.path.basename(h)


def classify_cmd(cmd):
    """Return (action_class, reads, writes, opaque, implicit_reads)."""
    reads, writes = set(), set()
    opaque = False
    implicit = False
    classes = []
    for seg in split_segments(cmd):
        head = seg_head(seg)
        cls = "OTHER"
        if WAIT_RE.search(seg):
            cls = "WAIT"
        elif PROFILE == "programbench" and PB_GOLD_RE.search(seg) and not PB_OWN_RE.search(seg):
            cls = "PROBE_GOLD"
        elif TEST_RE.search(seg) or (PROFILE == "programbench" and PB_TEST_RE.search(seg)):
            cls = "TEST"
        elif BUILD_RE.search(seg) or (PROFILE == "programbench" and PB_BUILD_RE.search(seg)):
            cls = "BUILD"
        elif PROFILE == "programbench" and PB_OWN_RE.search(seg):
            cls = "EXEC_OWN"
            implicit = True
        elif head in WRITE_HEADS or (re.search(r"(^|\s)>>?\s*\S", seg) and (PROFILE != "programbench" or any(
                norm_path(m.group(1)) for m in re.finditer(r">>?\s*([\w./+-]+)", seg)))):
            cls = "EDIT"
        elif PY_RE.search(seg) or head.startswith("python"):
            cls = "EXEC_OWN"
        elif head in READ_HEADS:
            cls = "READ"
        if PROFILE == "programbench":
            for m in PB_PATH_RE.finditer(seg):
                p = norm_path(m.group(1))
                if p and p not in writes and p != "executable":
                    reads.add(p)
        # redirect targets are writes
        for m in re.finditer(r">>?\s*([\w./+-]+)", seg):
            p = norm_path(m.group(1))
            if p:
                writes.add(p)
        if head == "tee":
            for m in re.finditer(r"tee\s+(-a\s+)?([\w./+-]+)", seg):
                p = norm_path(m.group(2))
                if p:
                    writes.add(p)
        if head in ("rm", "mv", "cp", "touch", "chmod", "mkdir"):
            for tok in seg.split()[1:]:
                p = norm_path(tok)
                if p:
                    writes.add(p)
        for m in PATH_RE.finditer(seg):
            p = norm_path(m.group(1))
            if p and p not in writes:
                reads.add(p)
        if cls == "EXEC_OWN" and re.search(r"open\([^)]*['\"]w", seg):
            opaque = True
        if IMPORT_RE.search(seg):
            implicit = True
        classes.append(cls)
    prio = ["TEST", "BUILD", "EDIT", "EXEC_OWN", "PROBE_GOLD", "READ", "WAIT", "OTHER"]
    cls = next((c for c in prio if c in classes), "OTHER")
    return cls, sorted(reads), sorted(writes), opaque, implicit


def parse_patch_stdout(stdout):
    files = []
    for line in stdout.splitlines():
        m = re.match(r"^([AMD])\s+(\S+)", line.strip())
        if m:
            p = norm_path(m.group(2))
            if p:
                files.append((m.group(1), p))
    return files


def load_rollout(path):
    rows = []
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def first_meta(rows):
    for r in rows:
        if r.get("type") == "session_meta":
            return r.get("payload") or {}
    return {}


def parse_cell(cell_dir, cell_id, workspace_files):
    files = sorted(glob.glob(os.path.join(cell_dir, "agent", "sessions", "**", "rollout-*.jsonl"), recursive=True))
    if not files:
        raise SystemExit(f"no rollout files under {cell_dir}")
    threads = []
    for f in files:
        rows = load_rollout(f)
        meta = first_meta(rows)
        tid = meta.get("id")
        parent = meta.get("parent_thread_id")
        threads.append({"file": f, "rows": rows, "thread_id": tid, "parent": parent, "meta": meta})
    roots = [t for t in threads if not t["parent"]]
    if len(roots) != 1:
        print(f"warning: {len(roots)} root threads", file=sys.stderr)
    root = roots[0]
    short = {}
    actor_of = {}
    actor_of[root["thread_id"]] = "main"
    children = sorted([t for t in threads if t["parent"]], key=lambda t: t["meta"].get("timestamp", ""))
    for t in children:
        actor_of[t["thread_id"]] = "child:" + t["thread_id"][-6:]
    # agent_path -> thread id (from sub_agent_activity in main)
    path_to_thread = {}
    for r in root["rows"]:
        p = r.get("payload") or {}
        if r.get("type") == "event_msg" and p.get("type") == "sub_agent_activity" and p.get("agent_thread_id"):
            path_to_thread[p.get("agent_path")] = p["agent_thread_id"]
        # Codex 0.154: the same fact arrives as item_completed/SubAgentActivity
        if (r.get("type") == "event_msg" and p.get("type") == "item_completed" and isinstance(p.get("item"), dict)
                and p["item"].get("type") == "SubAgentActivity" and p["item"].get("agent_thread_id")):
            path_to_thread[p["item"].get("agent_path")] = p["item"]["agent_thread_id"]

    events = []
    stats = Counter()
    for t in threads:
        actor = actor_of[t["thread_id"]]
        parent_actor = actor_of.get(t["parent"]) if t["parent"] else None
        rows = t["rows"]
        start = 0
        if t["parent"]:
            for i, r in enumerate(rows):
                if r.get("type") == "event_msg" and (r.get("payload") or {}).get("type") == "thread_settings_applied":
                    start = i + 1
                    break
        pending_call = None
        n_think = 0
        pending_think = ""
        for r in rows[start:]:
            typ = r.get("type")
            p = r.get("payload") or {}
            ts = r.get("timestamp")
            if typ == "response_item":
                pt = p.get("type")
                if pt == "reasoning":
                    n_think += 1
                    stats[(actor, "think")] += 1
                    if WITH_BODIES:
                        summ = p.get("summary") or []
                        txt = "\n".join(str(x.get("text", "")) for x in summ if isinstance(x, dict))
                        if txt:
                            pending_think = (pending_think + "\n" + txt) if pending_think else txt
                    continue
                if pt == "custom_tool_call":
                    inp = p.get("input", "") or ""
                    fns = re.findall(r"tools\.(\w+)\(", inp)
                    cmds = extract_cmds(inp)
                    cls, reads, writes, opaque, implicit = "OTHER", [], [], False, False
                    heads = []
                    if cmds:
                        rs, ws = set(), set()
                        clss = []
                        for c in cmds:
                            c_cls, c_r, c_w, c_o, c_i = classify_cmd(c)
                            clss.append(c_cls)
                            rs.update(c_r)
                            ws.update(c_w)
                            opaque = opaque or c_o
                            implicit = implicit or c_i
                            hd = seg_head(split_segments(c)[0]) if split_segments(c) else ""
                            heads.append(hd)
                        prio = ["TEST", "BUILD", "EDIT", "EXEC_OWN", "PROBE_GOLD", "READ", "WAIT", "OTHER"]
                        cls = next((c for c in prio if c in clss), "OTHER")
                        reads, writes = sorted(rs), sorted(ws)
                    if "apply_patch" in fns:
                        cls = "EDIT"
                        heads.append("apply_patch")
                    if "update_plan" in fns and cls == "OTHER":
                        cls = "OTHER"
                        heads.append("update_plan")
                    if "send_message" in fns:
                        heads.append("send_message")
                    if implicit:
                        if PROFILE == "programbench":
                            reads = sorted(set(reads) | {f for f in workspace_files if f.endswith(PB_SOURCE_GLOBS) and "/" not in f})
                        else:
                            reads = sorted(set(reads) | {f for f in workspace_files if any(f.startswith(pre) for pre in PACKAGES.values()) and f.endswith(".py")})
                    ev = {
                        "cell": cell_id, "actor": actor, "parent_actor": parent_actor, "t": ts,
                        "kind": "call", "action_class": cls, "tool_fns": sorted(set(fns)),
                        "cmd_head": heads[0] if heads else "", "cmd_heads": heads,
                        "n_cmds": len(cmds), "n_chars": len(inp),
                        "reads": reads, "writes": writes, "patch_ops": [],
                        "opaque_write": opaque, "implicit_reads": implicit,
                        "n_think_before": n_think, "thread_id": t["thread_id"],
                        "tool_call_id": p.get("call_id"), "status": None,
                    }
                    if WITH_BODIES:
                        ev["cmd_text"] = cmds if cmds else [inp[:OUT_TEXT_LIMIT]]
                        if pending_think:
                            ev["think_text"] = pending_think
                            pending_think = ""
                    n_think = 0
                    events.append(ev)
                    pending_call = ev
                    stats[(actor, "call")] += 1
                    continue
                if pt == "custom_tool_call_output":
                    out = p.get("output")
                    txt = ""
                    if isinstance(out, list):
                        txt = "".join(str(x.get("text", "")) for x in out if isinstance(x, dict))
                    elif isinstance(out, str):
                        txt = out
                    status = "ok"
                    m = re.search(r"exit(?:ed)?(?: with)? code[: ]+(\d+)", txt[:300], re.I)
                    if m and m.group(1) != "0":
                        status = "exit:" + m.group(1)
                    elif re.search(r"Traceback|FAILED|Error", txt[:4000]):
                        status = "err_text"
                    if pending_call is not None and pending_call.get("tool_call_id") == p.get("call_id"):
                        pending_call["status"] = status
                        pending_call["n_out_chars"] = len(txt)
                        if WITH_BODIES:
                            pending_call["out_text"] = txt[:OUT_TEXT_LIMIT] + ("\n…[截断，共 %d 字符]" % len(txt) if len(txt) > OUT_TEXT_LIMIT else "")
                            summ = re.findall(r"^[= ]*((?:\d+ (?:passed|failed|errors?|skipped|xfailed|xpassed|warnings?)[, ]*)+(?:in [\d.]+s)?)[= ]*$", txt, re.M)
                            if summ:
                                pending_call["pytest_summary"] = summ[-1].strip()
                    else:
                        events.append({"cell": cell_id, "actor": actor, "parent_actor": parent_actor, "t": ts,
                                       "kind": "result", "action_class": "OTHER", "n_chars": len(txt),
                                       "status": status, "thread_id": t["thread_id"], "tool_call_id": p.get("call_id")})
                    stats[(actor, "result")] += 1
                    continue
                if pt == "function_call":
                    name = p.get("name")
                    args = p.get("arguments")
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except json.JSONDecodeError:
                            args = {}
                    args = args or {}
                    msg = str(args.get("message", ""))
                    scope = sorted({q for q in (norm_path(x) for x in PATH_RE.findall(msg)) if q})
                    ev = {"cell": cell_id, "actor": actor, "parent_actor": parent_actor, "t": ts,
                          "kind": "spawn" if name == "spawn_agent" else "call",
                          "action_class": "DELEGATE" if name == "spawn_agent" else "OTHER",
                          "cmd_head": name, "n_chars": len(msg), "prompt_len": len(msg),
                          "declared_scope": scope, "task_name": args.get("task_name"),
                          "fork_turns": args.get("fork_turns"), "reads": [], "writes": [],
                          "n_think_before": n_think, "thread_id": t["thread_id"],
                          "tool_call_id": p.get("call_id"), "status": None, "child_thread": None}
                    if WITH_BODIES:
                        enc = msg.startswith("gAAAAA")
                        ev["prompt_encrypted"] = enc
                        ev["prompt_text"] = None if enc else msg
                        ev["fcall_args"] = {k: v for k, v in args.items() if k != "message"}
                    n_think = 0
                    events.append(ev)
                    pending_call = ev
                    stats[(actor, "spawn" if name == "spawn_agent" else "fcall")] += 1
                    continue
                if pt == "function_call_output":
                    out = p.get("output")
                    try:
                        o = json.loads(out) if isinstance(out, str) else (out or {})
                    except json.JSONDecodeError:
                        o = {}
                    if pending_call is not None and pending_call.get("tool_call_id") == p.get("call_id"):
                        pending_call["status"] = "ok"
                        tn = o.get("task_name") if isinstance(o, dict) else None
                        if tn and tn in path_to_thread:
                            pending_call["child_thread"] = path_to_thread[tn]
                            pending_call["child_actor"] = actor_of.get(path_to_thread[tn])
                    continue
                if pt == "agent_message":
                    author = p.get("author")
                    recip = p.get("recipient")
                    content = p.get("content") or []
                    n = sum(len(str(c.get("text", ""))) for c in content if isinstance(c, dict))
                    if actor == "main" and author and author != "/root":
                        tid = path_to_thread.get(author)
                        events.append({"cell": cell_id, "actor": actor, "parent_actor": parent_actor, "t": ts,
                                       "kind": "child_return", "action_class": "CHILD_RETURN",
                                       "cmd_head": "return", "n_chars": n, "from_actor": actor_of.get(tid),
                                       "from_thread": tid, "reads": [], "writes": [], "n_think_before": n_think,
                                       "thread_id": t["thread_id"], "status": "ok",
                                       **({"report_text": "".join(str(c.get("text", "")) for c in content if isinstance(c, dict))} if WITH_BODIES else {})})
                        n_think = 0
                        stats[(actor, "child_return")] += 1
                    elif actor != "main" and author == "/root":
                        events.append({"cell": cell_id, "actor": actor, "parent_actor": parent_actor, "t": ts,
                                       "kind": "user_turn", "action_class": "OTHER", "cmd_head": "prompt",
                                       "n_chars": n, "reads": [], "writes": [], "thread_id": t["thread_id"], "status": "ok",
                                       **({"msg_text": "".join(str(c.get("text", "")) for c in content if isinstance(c, dict))} if WITH_BODIES else {})})
                    continue
                if pt == "message":
                    role = p.get("role")
                    content = p.get("content") or []
                    n = sum(len(str(c.get("text", ""))) for c in content if isinstance(c, dict))
                    if role == "assistant":
                        events.append({"cell": cell_id, "actor": actor, "parent_actor": parent_actor, "t": ts,
                                       "kind": "msg", "action_class": "OTHER", "cmd_head": "say", "n_chars": n,
                                       "reads": [], "writes": [], "n_think_before": n_think,
                                       "thread_id": t["thread_id"], "status": "ok",
                                       **({"msg_text": "".join(str(c.get("text", "")) for c in content if isinstance(c, dict))} if WITH_BODIES else {})})
                        n_think = 0
                        stats[(actor, "msg")] += 1
                    elif role == "user" and actor == "main":
                        events.append({"cell": cell_id, "actor": actor, "parent_actor": parent_actor, "t": ts,
                                       "kind": "user_turn", "action_class": "OTHER", "cmd_head": "task",
                                       "n_chars": n, "reads": [], "writes": [], "thread_id": t["thread_id"], "status": "ok",
                                       **({"msg_text": "".join(str(c.get("text", "")) for c in content if isinstance(c, dict))} if WITH_BODIES else {})})
                    continue
            elif typ == "event_msg":
                pt = p.get("type")
                if pt == "patch_apply_end":
                    ops = parse_patch_stdout(p.get("stdout", "") or "")
                    if pending_call is not None:
                        pending_call["patch_ops"] = ops
                        pending_call["writes"] = sorted(set(pending_call.get("writes", [])) | {f for _, f in ops})
                        pending_call["action_class"] = "EDIT"
                        pending_call["patch_ok"] = bool(p.get("success"))
                        if WITH_BODIES:
                            pch = []
                            for path, ch in (p.get("changes") or {}).items():
                                np_ = norm_path(path)
                                plus, minus = diff_counts(ch)
                                pch.append({"path": np_ or path, "type": ch.get("type"), "plus": plus, "minus": minus,
                                            "move_path": norm_path(ch.get("move_path")) if ch.get("move_path") else None,
                                            "content": ch.get("content"), "unified_diff": ch.get("unified_diff")})
                            pending_call["patch"] = pch
                    stats[(actor, "patch")] += 1
                elif pt == "item_completed" and isinstance(p.get("item"), dict) and p["item"].get("type") in ("FileChange", "ContextCompaction"):
                    # Codex 0.154: patches arrive as item_completed/FileChange (same `changes` dict as
                    # patch_apply_end, no stdout summary); compaction as item_completed/ContextCompaction.
                    item = p["item"]
                    if item["type"] == "ContextCompaction":
                        events.append({"cell": cell_id, "actor": actor, "parent_actor": parent_actor, "t": ts,
                                       "kind": "compaction", "action_class": "OTHER", "cmd_head": "compact",
                                       "n_chars": 0, "reads": [], "writes": [], "thread_id": t["thread_id"], "status": "ok"})
                    else:
                        changes = item.get("changes") or {}
                        opmap = {"add": "A", "update": "M", "delete": "D"}
                        ops = [(opmap.get(ch.get("type"), "M"), norm_path(path) or path) for path, ch in changes.items()]
                        if pending_call is not None:
                            pending_call["patch_ops"] = ops
                            pending_call["writes"] = sorted(set(pending_call.get("writes", [])) | {f for _, f in ops})
                            pending_call["action_class"] = "EDIT"
                            pending_call["patch_ok"] = item.get("status", "completed") == "completed"
                            if WITH_BODIES:
                                pch = []
                                for path, ch in changes.items():
                                    np_ = norm_path(path)
                                    plus, minus = diff_counts(ch)
                                    pch.append({"path": np_ or path, "type": ch.get("type"), "plus": plus, "minus": minus,
                                                "move_path": norm_path(ch.get("move_path")) if ch.get("move_path") else None,
                                                "content": ch.get("content"), "unified_diff": ch.get("unified_diff")})
                                pending_call["patch"] = pch
                        stats[(actor, "patch")] += 1
                elif pt == "token_count":
                    info = p.get("info") or {}
                    last = info.get("last_token_usage") or {}
                    if pending_call is not None:
                        pending_call["tok_in"] = last.get("input_tokens")
                        pending_call["tok_out"] = last.get("output_tokens")
                        pending_call["tok_cached"] = last.get("cached_input_tokens")
                elif pt == "context_compacted":
                    events.append({"cell": cell_id, "actor": actor, "parent_actor": parent_actor, "t": ts,
                                   "kind": "compaction", "action_class": "OTHER", "cmd_head": "compact",
                                   "n_chars": 0, "reads": [], "writes": [], "thread_id": t["thread_id"], "status": "ok"})
                elif pt == "task_complete":
                    if actor != "main":
                        events.append({"cell": cell_id, "actor": actor, "parent_actor": parent_actor, "t": ts,
                                       "kind": "thread_end", "action_class": "OTHER", "cmd_head": "end",
                                       "n_chars": len(str(p.get("last_agent_message") or "")),
                                       "duration_ms": p.get("duration_ms"), "reads": [], "writes": [],
                                       "agent_nickname": t["meta"].get("agent_nickname"), "agent_path": t["meta"].get("agent_path"),
                                       "thread_id": t["thread_id"], "status": "ok",
                                       **({"msg_text": str(p.get("last_agent_message") or "")} if WITH_BODIES else {})})
                    else:
                        events.append({"cell": cell_id, "actor": actor, "parent_actor": parent_actor, "t": ts,
                                       "kind": "thread_end", "action_class": "OTHER", "cmd_head": "end",
                                       "n_chars": len(str(p.get("last_agent_message") or "")),
                                       "duration_ms": p.get("duration_ms"), "reads": [], "writes": [],
                                       "thread_id": t["thread_id"], "status": "ok"})
    events.sort(key=lambda e: (e.get("t") or "", 0 if e["actor"] == "main" else 1))
    for i, e in enumerate(events):
        e["seq"] = i
        e.setdefault("reads", [])
        e.setdefault("writes", [])
    if PROFILE == "programbench":
        pb_gold_state_pass(events)
    return events, stats, actor_of


def _cmd_join(e):
    ct = e.get("cmd_text") or []
    return "\n".join(ct) if isinstance(ct, list) else str(ct)


def pb_gold_state_pass(events):
    """ProgramBench: ./executable is the gold binary until (a) the agent moves it elsewhere
    (`mv executable <dest>`: dest becomes the gold, ./executable becomes the agent's build) or
    (b) the agent runs its own compile.sh, which overwrites ./executable.  Re-label PROBE_GOLD /
    EXEC_OWN accordingly (workspace is shared, so the state is global in seq order)."""
    gold_alias = None
    gold_overwritten = False
    for e in events:
        if e.get("kind") != "call":
            continue
        cmd = _cmd_join(e)
        if not cmd:
            continue
        hits_alias = bool(gold_alias and gold_alias in cmd)
        hits_exe = bool(re.search(r"(^|[\s;&|(])\./executable(\s|$)", cmd, re.M))
        own = bool(gold_overwritten or gold_alias)
        if hits_alias and hits_exe and own:
            e["action_class"] = "EXEC_OWN"
            e["implicit_reads"] = True
            e["differential"] = True
            e["gold_ref"] = gold_alias
        elif hits_alias:
            e["action_class"] = "PROBE_GOLD"
            e["gold_ref"] = gold_alias
        elif hits_exe and own and e["action_class"] == "PROBE_GOLD":
            e["action_class"] = "EXEC_OWN"
            e["implicit_reads"] = True
            e["gold_ref"] = "own build at ./executable"
        elif hits_exe and not own and PB_OWN_RE.search(cmd) and e["action_class"] == "EXEC_OWN":
            e["differential"] = True
            e["gold_ref"] = "./executable"
        m = re.search(r"\bmv\s+(?:/workspace/)?(?:\./)?executable\s+(\S+)", cmd)
        if m:
            gold_alias = m.group(1)
            e["gold_moved_to"] = gold_alias
        if re.search(r"(^|[\s;&|(])(\./|sh\s+|bash\s+)compile\.sh", cmd, re.M):
            gold_overwritten = True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cell_dir")
    ap.add_argument("out")
    ap.add_argument("--cell-id", default=None)
    ap.add_argument("--with-bodies", action="store_true", help="keep command/output/message/report/patch text (local use)")
    ap.add_argument("--profile", default="nl2repo", choices=["nl2repo", "programbench"], help="task profile for command classification")
    a = ap.parse_args()
    global WITH_BODIES
    WITH_BODIES = a.with_bodies
    set_profile(a.profile)
    cell_dir = a.cell_dir.rstrip("/")
    cell_id = a.cell_id or os.path.basename(os.path.dirname(cell_dir)) + "/" + os.path.basename(cell_dir)
    ws = os.path.join(cell_dir, "artifacts", "workspace")
    ws_files = set()
    for root, _, fs in os.walk(ws):
        for f in fs:
            rel = os.path.relpath(os.path.join(root, f), ws)
            if "/.git/" in "/" + rel or rel.startswith(".git/") or "__pycache__" in rel:
                continue
            ws_files.add(rel)
    set_packages(detect_packages(ws_files))
    print(f"packages: {PACKAGES}", file=sys.stderr)
    events, stats, actor_of = parse_cell(cell_dir, cell_id, ws_files)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as fh:
        for e in events:
            fh.write(json.dumps(e, ensure_ascii=False) + "\n")
    print(f"{cell_id}: {len(events)} events, actors={sorted(set(actor_of.values()))}", file=sys.stderr)
    for k, v in sorted(stats.items()):
        print(f"  {k[0]:>14} {k[1]:<13} {v}", file=sys.stderr)
    calls = [e for e in events if e["kind"] == "call"]
    unknown = [e for e in calls if not e["reads"] and not e["writes"] and e["action_class"] not in ("OTHER", "WAIT")]
    print(f"  exec calls={len(calls)} unknown-target={len(unknown)} ({100.0*len(unknown)/max(1,len(calls)):.1f}%)", file=sys.stderr)


if __name__ == "__main__":
    main()
