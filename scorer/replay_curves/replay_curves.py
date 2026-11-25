#!/usr/bin/env python3
"""Replay an NL2Repo outcome-study cell (Codex 0.147 rollout + final workspace) into a score/cost
curve over wall-clock time, without any model inference.

Plan: docs/PLAN_NL2REPO_OUTCOME_REPLAY_CURVES_20260925.md.

Per cell
  1. events   parse_codex_rollout.py --with-bodies (patch contents, command text, timestamps).
  2. forward  replay from the known initial workspace (NL2Repo: only start.md) through every event:
              apply_patch changes exactly; shell commands classified into exact effects (heredoc
              writes, rm, cp, mv, no-ops such as mkdir/chmod) or UNKNOWN for the files they may change
              (sed -i, formatters, python writing files, unparsed redirects ...).
  3. backward replay from the REAL final workspace down to t0: reverse-apply patch hunks; for
              events whose prior state cannot be derived from the later one (add, delete, heredoc,
              rm, cp) take the forward pre-state; UNKNOWN for unrecoverable writes.
  4. combine  per file after each touching event: backward state if known, else forward; both
              known and different -> backward (anchored on the real final tree), counted.
  5. grid     every --grid-min minutes from t0 (first main-thread event) plus the last event;
              the workspace at grid time g = combined state after the last event with t <= t0+g.
              A file still UNKNOWN at g is bracketed: variant "lo" uses its last known state
              before g (t0 state = absent), variant "hi" its next known state after g (final at the
              latest). Exact snapshots are scored once; inexact ones twice (score_lo/score_hi =
              min/max of the two).
  6. score    unchanged official verifier image, isolated scoring (per test file, failing ids
              alone; adjusted-v2 definition) via a verbatim copy of nl2repo_isolated_rescore_v3.py;
              the official full-suite re-run inside the same container gives the official-style
              count at every point too.
  7. cost     token_count rows per thread (children: after thread_settings_applied), deduped on the
              cumulative total, priced with paper/model-pricing-20260828.json semantics.

Subcommands
  build  --cells cells.json --out OUTROOT            steps 1-5 + 7 for every cell (no docker)
  score  --cells cells.json --out OUTROOT -P 4       step 6 for every snapshot not yet scored
  collect --cells cells.json --out OUTROOT > curves.json
cells.json: [{"key": "markupsafe/S0/R1", "task", "arm", "rep", "job", "trial", "dataset"}, ...]
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from replay_workspace import parse_hunks, locate, npath  # noqa: E402

UNKNOWN = "U"
ABSENT = "A"
SKIP_PARTS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".git", "build", "dist",
              ".tox", ".nox", ".venv", "venv", "node_modules", ".hypothesis", ".eggs", "htmlcov"}
INITIAL = {"start.md"}  # NL2Repo environment Dockerfile: workspace emptied, start.md copied in
PROFILE = "nl2repo"     # or "programbench" (--profile); set before build/score
INIT_STATE: dict = {}   # programbench: {path: content hash} of the environment image's /workspace

PRICES = {  # USD per 1M tokens, paper/model-pricing-20260828.json (standard tier)
    "gpt-5.6-sol": (4.0, 0.4, 20.0),
    "gpt-5.6-luna": None, "gpt-5.6-terra": None,  # filled from the pricing json when available
}


def load_prices(path: Path | None):
    if not path or not path.exists():
        return
    d = json.loads(path.read_text())["models"]
    for k, v in d.items():
        if not all(x in v for x in ("input", "cached_input", "output")):
            continue
        base = k.replace("-standard", "")
        if k.endswith("-standard") or base not in PRICES or PRICES.get(base) is None:
            PRICES[base] = (v["input"], v["cached_input"], v["output"])


def wpath(p: str | None) -> str | None:
    """Workspace-relative path, or None for paths outside /workspace (e.g. /tmp shims)."""
    if not p:
        return None
    if p.startswith("/") and not (p == "/workspace" or p.startswith("/workspace/")):
        return None
    return npath(p) or None


IRRELEVANT_EXT = (".png", ".jpg", ".jpeg", ".gif", ".ico", ".bmp", ".pdf", ".svg", ".webp", ".mp4", ".psd")


def skipped(p: str) -> bool:
    parts = p.split("/")
    if PROFILE == "programbench" and (parts[0] in ("target", "executable") or "target" in parts[:2]):
        return True   # cargo build output; the reference binary (excluded from artifacts and never scored)
    return any(x in SKIP_PARTS or x.endswith(".egg-info") for x in parts) or p.endswith((".pyc", ".pyo"))


def relevant(p: str) -> bool:
    """Files the official verifier can see: it removes /workspace/tests and packaging files, then copies
    the canonical tests in. Everything else (including an agent's test/ dir) stays and is importable."""
    if skipped(p) or p.lower().endswith(IRRELEVANT_EXT):
        return False
    if PROFILE == "programbench":
        return True
    if p in INITIAL:
        return False
    if p.split("/")[0] == "tests":
        return False
    return True


def h(b: bytes) -> str:
    return hashlib.sha1(b).hexdigest()[:16]


def ts(s: str) -> float:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


# ----------------------------------------------------------------------------------------------
# content store: states are ABSENT, UNKNOWN or a content hash; text is kept as bytes
class Store:
    def __init__(self):
        self.blobs: dict[str, bytes] = {}

    def put(self, b: bytes) -> str:
        k = h(b)
        self.blobs.setdefault(k, b)
        return k

    def put_lines(self, lines: list[str]) -> str:
        return self.put(("\n".join(lines) + ("\n" if lines else "")).encode("utf-8", "surrogateescape"))

    def lines(self, k: str) -> list[str]:
        s = self.blobs[k].decode("utf-8", "surrogateescape").split("\n")
        if s and s[-1] == "":
            s = s[:-1]
        return s


def known(s) -> bool:
    return s not in (UNKNOWN, None)


# ----------------------------------------------------------------------------------------------
# shell command classification
FORMATTER_NAMES = {"black", "ruff", "isort", "autopep8", "yapf", "autoflake", "pyupgrade", "2to3", "docformatter",
                   "add-trailing-comma", "reorder-python-imports"}
MUTATE_HEADS = {"sed", "perl", "git", "patch", "unzip", "tar", "rsync", "dd", "truncate", "ln", "install"}
BENIGN_HEADS = {"mkdir", "chmod", "chown", "ls", "cat", "head", "tail", "grep", "rg", "find", "stat", "wc",
                "echo", "printf", "cd", "pwd", "true", "false", "sleep", "diff", "cmp", "sort", "uniq",
                "awk", "nl", "file", "which", "test", "[", "env", "export", "set", "tree", "du", "date",
                "pytest", "tox", "timeout", "time", "xargs", "sha256sum", "md5sum", "realpath", "readlink",
                "basename", "dirname", "cut", "tr", "column", "less", "more", "od", "hexdump", "strings",
                "pip", "pip3", "uv", "python-config", "unset", "source", ".", "exit", "command", "type",
                "mypy", "pyflakes", "flake8", "pylint", "pycodestyle", "pydocstyle", "coverage"}
# file-writing calls in Python code (not str.replace / sys.stdout.write)
PY_WRITE = re.compile(r"write_text\(|write_bytes\(|open\([^)]*['\"](w|a|x|wb|ab|w\+|r\+)['\"]|"
                      r"mode\s*=\s*['\"][wax]|shutil\.(copy\w*|move|rmtree)\(|os\.(remove|unlink|rename|replace)\(|"
                      r"\.unlink\(|\.touch\(|os\.makedirs")
STR_LIT = re.compile(r"['\"]([^'\"\n]{1,200})['\"]")
HEREDOC_START = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][\w]*)\1")
NONPATH_PREFIX = ("/tmp", "/dev", "/proc", "/usr", "/etc", "/root", "/opt", "/var", "/home", "/nl2repo", "http")


def norm_target(p: str, cwd_ws: bool) -> str | None:
    p = p.strip().strip("'\"")
    if not p or p.startswith("-") or p.startswith("&"):
        return None
    if p in (".", "./", "/workspace", "/workspace/"):
        return "." if (cwd_ws or p.startswith("/workspace")) else None
    if p.startswith("/workspace/"):
        return npath(p)
    if p.startswith("/") or p.startswith("~") or "$" in p:
        return None
    if not cwd_ws:
        return None
    return os.path.normpath(p)


def expand(target: str, state: dict) -> list[str]:
    """Files covered by a path or glob target given the current file universe."""
    import fnmatch
    if target == ".":
        return [p for p in state if state[p] != ABSENT]
    if any(c in target for c in "*?["):
        return [p for p in state if state[p] != ABSENT and fnmatch.fnmatch(p, target)]
    if target in state and state[target] != ABSENT:
        return [target]
    pre = target.rstrip("/") + "/"
    under = [p for p in state if p.startswith(pre) and state[p] != ABSENT]
    return under if under else [target]


def cd_in_ws(tgt: str, cur: bool) -> bool:
    """Whether the shell is in the workspace after `cd tgt`. A target built from a shell variable or
    command substitution ($tmp, $(mktemp -d)) is assumed to be outside (agents use it for temp dirs)."""
    if tgt.startswith("/workspace"):
        return True
    if tgt.startswith(("/", "~", "-")) or "$" in tgt or "`" in tgt:
        return False
    return cur


def split_heredocs(cmd: str):
    """Return (shell_lines, heredocs) where heredocs = [(header_line, body_text)]."""
    lines = cmd.split("\n")
    out, docs, i = [], [], 0
    while i < len(lines):
        ln = lines[i]
        m = HEREDOC_START.search(ln)
        if m and "<<<" not in ln:
            tag, strip = m.group(2), "<<-" in ln
            body, j = [], i + 1
            while j < len(lines) and (lines[j].strip() if strip else lines[j]) != tag:
                body.append(lines[j].lstrip("\t") if strip else lines[j])
                j += 1
            docs.append((ln, "\n".join(body) + "\n", len(out)))
            out.append(ln)
            i = j + 1
        else:
            out.append(ln)
            i += 1
    return out, docs


def tokens(seg: str) -> list[str]:
    try:
        lx = shlex.shlex(seg, posix=True, punctuation_chars=";&|<>")
        lx.whitespace_split = True
        return list(lx)
    except ValueError:
        return seg.split()


def split_redirects(toks: list[str]):
    """(argv, [(op, target)]) with redirections removed; fd duplications (2>&1) and /dev/* ignored."""
    argv, red, i = [], [], 0
    while i < len(toks):
        t = toks[i]
        if t in (">", ">>", "&>", ">|", "&>>"):
            if argv and argv[-1].isdigit():
                argv.pop()
            tgt = toks[i + 1] if i + 1 < len(toks) else ""
            if tgt == "&" or tgt.startswith("&"):
                i += 3 if tgt == "&" else 2
                continue
            red.append((t, tgt))
            i += 2
            continue
        if t in ("<", "<<", "<<<", "<&"):
            i += 2
            continue
        argv.append(t)
        i += 1
    return argv, red


def py_targets(code: str, state: dict, ev_writes: list[str]) -> list[str]:
    """Workspace files a Python snippet may write: only if it calls a file-writing API, and then the
    string literals in it that name workspace paths (plus what the parser attributed to the call)."""
    if not PY_WRITE.search(code):
        return []
    out = set()
    for lit in STR_LIT.findall(code):
        if lit.startswith(NONPATH_PREFIX) or " " in lit or len(lit) < 2:
            continue
        p = norm_target(lit, True)
        if not p or p == ".":
            continue
        if p in state or any(q.startswith(p.rstrip("/") + "/") for q in state) or re.search(r"\.(py|pyi|cfg|toml|txt|md|json|ya?ml|ini)$", p):
            out.add(p)
    out |= {w for w in ev_writes if relevant(w)}
    return sorted(out)


def classify(cmd: str, state: dict, store: Store, ev_writes: list[str]):
    """Effects of one shell command on the workspace, given the forward state before it.

    Returns effects = {path: ABSENT | UNKNOWN | content-hash}.
    """
    eff: dict[str, str] = {}
    lines, docs = split_heredocs(cmd)
    cwd_ws = True

    def unknown(target: str, only_py: bool = False):
        for f in expand(target, state):
            if relevant(f) and (not only_py or f.endswith(".py")):
                eff.setdefault(f, UNKNOWN)

    def cwd_at(upto: int) -> bool:
        ws = True
        for raw in lines[:upto + 1]:
            t = tokens(re.sub(r"<<-?\s*(['\"]?)\w+\1", " ", raw))
            for k, tok in enumerate(t):
                if tok == "cd" and (k == 0 or t[k - 1] in (";", "&&", "||", "|", "(", "{")):
                    tgt = t[k + 1] if k + 1 < len(t) else "~"
                    ws = cd_in_ws(tgt, ws)
        return ws

    for header, body, hidx in docs:
        cwd_ws = cwd_at(hidx)
        htoks = tokens(re.sub(r"<<-?\s*(['\"]?)\w+\1", " ", header))
        # last pipeline stage of the header line decides who consumes the heredoc
        argv, red = split_redirects(htoks)
        heads = [os.path.basename(t) for t in argv if t not in ("sudo", "env")]
        head = heads[0] if heads else ""
        body_b = body.encode("utf-8", "surrogateescape")
        if head in ("cat", "tee"):
            tgts = [(op, t) for op, t in red] if head == "cat" else \
                   [(">>" if "-a" in argv else ">", a) for a in argv[1:] if not a.startswith("-")] + red
            for op, t in tgts:
                p = norm_target(t, cwd_ws)
                if not p or p == ".":
                    continue
                if op.endswith(">>"):
                    prev = eff.get(p, state.get(p, ABSENT))
                    if prev == ABSENT:
                        eff[p] = store.put(body_b)
                    elif known(prev):
                        eff[p] = store.put(store.blobs[prev] + body_b)
                    else:
                        eff[p] = UNKNOWN
                else:
                    eff[p] = store.put(body_b)
        elif re.match(r"python3?(\.\d+)?$", head):
            for t in py_targets(body, state, ev_writes):
                unknown(t)
        elif head in ("bash", "sh"):
            sub = classify(body, state, store, ev_writes)
            eff.update(sub)
    cwd_ws = True
    text = "\n".join(lines)
    text = re.sub(r"<<-?\s*(['\"]?)\w+\1", " ", text)
    for raw in re.split(r"\n", text):
        toks = tokens(raw)
        # split into simple commands on ; && || |
        cur: list[str] = []
        segs = []
        for t in toks + [";"]:
            if t in (";", "&&", "||", "|", "&", ";;", "|&"):
                if cur:
                    segs.append(cur)
                cur = []
            else:
                cur.append(t)
        for seg in segs:
            argv, red = split_redirects(seg)
            while argv and re.match(r"^\w+=", argv[0]):
                argv = argv[1:]
            while argv and argv[0] in ("sudo", "nice", "env", "command", "exec", "then", "do", "else", "{", "("):
                if argv[0] == "command" and len(argv) > 1 and argv[1] in ("-v", "-V"):
                    argv = []
                    break
                argv = argv[1:]
            if argv and argv[0] == "timeout":
                argv = argv[2:]
            for op, t in red:
                p = norm_target(t, cwd_ws)
                if p and p != "." and p not in eff:
                    eff[p] = UNKNOWN if relevant(p) else ABSENT
            if not argv:
                continue
            head = os.path.basename(argv[0])
            args = [a for a in argv[1:] if not a.startswith("-")]
            flags = [a for a in argv[1:] if a.startswith("-")]
            if head == "cd":
                tgt = argv[1] if len(argv) > 1 else "~"
                cwd_ws = cd_in_ws(tgt, cwd_ws)
                continue
            if head in ("rm", "rmdir", "unlink"):
                for a in args:
                    p = norm_target(a, cwd_ws)
                    if p and p != ".":
                        for f in expand(p, state):
                            eff[f] = ABSENT
                continue
            if head in ("cp", "mv") and len(args) >= 2:
                srcs, dst = args[:-1], norm_target(args[-1], cwd_ws)
                for s in srcs:
                    sp = norm_target(s, cwd_ws)
                    if not dst or dst == ".":
                        if dst == "." and sp:
                            for f in expand(sp, state):
                                tgt = os.path.basename(f)
                                eff[tgt] = eff.get(f, state.get(f, UNKNOWN))
                                if head == "mv":
                                    eff[f] = ABSENT
                        elif head == "mv" and sp:
                            for f in expand(sp, state):
                                eff[f] = ABSENT
                        continue
                    d = dst.rstrip("/")
                    dst_is_dir = dst.endswith("/") or len(srcs) > 1 or \
                        any(p.startswith(d + "/") and state[p] != ABSENT for p in state)
                    if not sp:  # from outside the workspace (e.g. /tmp/x.py): content unknown
                        eff[d + "/" + os.path.basename(s.rstrip("/")) if dst_is_dir else d] = UNKNOWN
                        continue
                    files = expand(sp, state)
                    for f in files:
                        st = eff.get(f, state.get(f, ABSENT))
                        if f == sp:
                            tgt = d + "/" + os.path.basename(f) if dst_is_dir else d
                        else:
                            rel = f[len(sp.rstrip("/")) + 1:]
                            tgt = (d + "/" + os.path.basename(sp.rstrip("/")) + "/" + rel) if dst_is_dir else d + "/" + rel
                        eff[tgt] = st if st != ABSENT else UNKNOWN
                        if head == "mv":
                            eff[f] = ABSENT
                continue
            if head == "touch":
                for a in args:
                    p = norm_target(a, cwd_ws)
                    if p and p != "." and eff.get(p, state.get(p, ABSENT)) == ABSENT:
                        eff[p] = store.put(b"")
                continue
            mod = None
            if re.match(r"python3?(\.\d+)?$", head) and "-m" in argv:
                i = argv.index("-m")
                mod = argv[i + 1] if i + 1 < len(argv) else None
            fmt = head if head in FORMATTER_NAMES else (mod if mod in FORMATTER_NAMES else None)
            if fmt:
                fargs = argv[argv.index(fmt) + 1:] if fmt in argv else argv[1:]
                if any(f.startswith("--version") or f in ("-V", "--help", "-h", "--check", "--diff", "--check-only") for f in fargs):
                    continue
                if fmt == "ruff" and not ("--fix" in fargs or "format" in fargs):
                    continue
                if fmt in ("autopep8", "yapf", "2to3") and not any(f in ("-i", "--in-place", "-w", "--write") for f in fargs):
                    continue
                tg = [norm_target(a, cwd_ws) for a in fargs if not a.startswith("-") and a not in ("format", "check")]
                for t in ([t for t in tg if t] or ["."]):
                    unknown(t, only_py=True)
                continue
            if head in ("sed", "perl"):
                if not any(re.match(r"^-\w*i", f) for f in flags):
                    continue
                for a in args[1:]:
                    p = norm_target(a, cwd_ws)
                    if p:
                        unknown(p)
                continue
            if head == "git":
                if not cwd_ws:
                    continue
                if "-C" in argv:
                    c_ = argv[argv.index("-C") + 1] if argv.index("-C") + 1 < len(argv) else ""
                    if norm_target(c_, cwd_ws) is None:
                        continue
                sub = [a for a in argv[1:] if not a.startswith("-") and a not in (argv[argv.index("-C") + 1] if "-C" in argv and argv.index("-C") + 1 < len(argv) else "",)]
                if not (set(sub[:1]) & {"checkout", "restore", "reset", "stash", "apply", "mv", "rm", "clean",
                                        "merge", "rebase", "pull", "am", "cherry-pick", "switch"}):
                    continue
                if sub[:1] == ["clean"] and any("n" in f for f in flags if not f.startswith("--")):
                    continue
                if sub[:1] in (["checkout"], ["restore"], ["rm"], ["mv"]) and len(sub) > 1 and "--" in argv:
                    for a in argv[argv.index("--") + 1:]:
                        t_ = norm_target(a, cwd_ws)
                        if t_:
                            unknown(t_)
                    continue
                unknown(".")
                continue
            if head == "dd":
                for a in argv[1:]:
                    if a.startswith("of="):
                        t_ = norm_target(a[3:], cwd_ws)
                        if t_ and t_ != ".":
                            unknown(t_)
                continue
            if head == "truncate":
                vals = {argv[i + 1] for i, a in enumerate(argv[:-1]) if a in ("-s", "--size", "-r")}
                for a in args:
                    if a in vals:
                        continue
                    t_ = norm_target(a, cwd_ws)
                    if t_ and t_ != ".":
                        unknown(t_)
                continue
            if head == "tar" and not (any("x" in f for f in flags) or (argv[1:2] and "x" in argv[1] and not argv[1].startswith("-"))):
                continue
            if head in ("tar", "unzip"):
                if head == "unzip" and ("-l" in flags or "-t" in flags or "-Z" in flags):
                    continue
                dest = None
                for flag in ("-d", "-C"):
                    if flag in argv and argv.index(flag) + 1 < len(argv):
                        dest = argv[argv.index(flag) + 1]
                if (dest is not None and norm_target(dest, cwd_ws) is None) or (dest is None and not cwd_ws):
                    continue
                unknown(norm_target(dest, cwd_ws) if dest else ".")
                continue
            if head == "ln":
                continue
            if head in MUTATE_HEADS:
                tg = [norm_target(a, cwd_ws) for a in args]
                tg = [t for t in tg if t and (t in state or any(p.startswith(t.rstrip("/") + "/") for p in state))]
                if not cwd_ws and not tg:
                    continue
                for t in tg:
                    unknown(t)
                continue
            if re.match(r"python3?(\.\d+)?$", head):
                if "-c" in argv:
                    code = argv[argv.index("-c") + 1] if argv.index("-c") + 1 < len(argv) else ""
                    for t in py_targets(code, state, ev_writes):
                        unknown(t)
                elif args and args[0].endswith(".py") and not re.search(r"(^|/)(test_|conftest)", args[0]) \
                        and mod is None and "setup.py" not in args[0]:
                    for w in ev_writes:
                        if relevant(w):
                            unknown(w)
                continue
    return eff


# ----------------------------------------------------------------------------------------------
# Codex apply_patch input format ("*** Begin Patch ... *** End Patch"). The patch_apply_end record's
# unified_diff occasionally drops a hunk (seen: wsgidav S0 R2 seq 51), so the agent's own input patch is
# the primary source; the recorded diff is the fallback.
PATCH_BLOCK = re.compile(r"\*\*\* Begin Patch\n.*?\n\*\*\* End Patch", re.S)


def extract_input_patches(cmd: str) -> list[str]:
    out = []
    if "*** Begin Patch\n" in cmd:
        out += PATCH_BLOCK.findall(cmd)
    if not out and "*** Begin Patch" in cmd:
        # JS exec wrapper: const patch = "<json string>";
        for m in re.finditer(r'"((?:[^"\\]|\\.)*\*\*\* Begin Patch(?:[^"\\]|\\.)*)"', cmd):
            try:
                out += PATCH_BLOCK.findall(json.loads('"' + m.group(1) + '"'))
            except Exception:
                continue
    return out


def parse_codex_patch(text: str) -> list[dict]:
    ops, cur, chunk = [], None, None
    for ln in text.split("\n")[1:]:
        if ln.startswith("*** End Patch"):
            break
        if ln.startswith("*** Add File: "):
            cur = {"type": "add", "path": wpath(ln[14:].strip()), "lines": []}
            ops.append(cur); chunk = None
        elif ln.startswith("*** Delete File: "):
            cur = {"type": "delete", "path": wpath(ln[17:].strip())}
            ops.append(cur); chunk = None
        elif ln.startswith("*** Update File: "):
            cur = {"type": "update", "path": wpath(ln[17:].strip()), "move": None, "chunks": []}
            ops.append(cur); chunk = None
        elif ln.startswith("*** Move to: ") and cur and cur["type"] == "update":
            cur["move"] = wpath(ln[13:].strip())
        elif ln.startswith("*** End of File"):
            if chunk is not None:
                chunk["eof"] = True
        elif cur is None:
            continue
        elif cur["type"] == "add":
            cur["lines"].append(ln[1:] if ln.startswith("+") else ln)
        elif cur["type"] == "update":
            if ln.startswith("@@"):
                chunk = {"ctx": ln[2:].strip() or None, "old": [], "new": [], "eof": False}
                cur["chunks"].append(chunk)
                continue
            if chunk is None:
                chunk = {"ctx": None, "old": [], "new": [], "eof": False}
                cur["chunks"].append(chunk)
            tag, body = (ln[:1], ln[1:]) if ln else (" ", "")
            if tag == " ":
                chunk["old"].append(body); chunk["new"].append(body)
            elif tag == "-":
                chunk["old"].append(body)
            elif tag == "+":
                chunk["new"].append(body)
            else:
                chunk["old"].append(ln); chunk["new"].append(ln)
    return ops


def _seek(lines: list[str], pat: list[str], start: int, eof: bool) -> int | None:
    if not pat:
        return len(lines)
    n, m = len(lines), len(pat)
    order = ([n - m] if eof and n - m >= start else []) + list(range(start, n - m + 1))
    for norm in (lambda x: x, str.rstrip, str.strip):
        pp = [norm(x) for x in pat]
        for i in order:
            if i >= 0 and [norm(x) for x in lines[i:i + m]] == pp:
                return i
    return None


def norm_text(lines: list[str]) -> list[str]:
    out = [x.rstrip() for x in lines]
    while out and out[-1] == "":
        out.pop()
    return out


def apply_codex_update(lines: list[str], chunks: list[dict], reverse: bool = False) -> list[str] | None:
    """Codex semantics: optional @@ context anchor, then the old block searched from a moving cursor
    (exact, then ignoring trailing, then all surrounding whitespace)."""
    cur = 0
    reps = []
    for ch in chunks:
        old, new = (ch["new"], ch["old"]) if reverse else (ch["old"], ch["new"])
        if ch["ctx"]:
            i = _seek(lines, [ch["ctx"]], cur, False)
            if i is None:
                return None
            cur = i + 1
        if not old:
            idx = len(lines) - (1 if lines and lines[-1] == "" else 0)
            reps.append((idx, 0, new))
            continue
        i = _seek(lines, old, cur, ch.get("eof", False))
        if i is None and old and old[-1] == "":
            old = old[:-1]
            new = new[:-1] if new and new[-1] == "" else new
            i = _seek(lines, old, cur, ch.get("eof", False))
        if i is None:
            return None
        reps.append((i, len(old), new))
        cur = i + len(old)
    out = list(lines)
    for i, n, new in sorted(reps, key=lambda r: r[0], reverse=True):
        out[i:i + n] = new
    if not reverse:
        while out and out[-1] == "":   # Codex writes an updated file with exactly one final newline
            out.pop()
    return out


# ----------------------------------------------------------------------------------------------
def rev_hunks(diff: str):
    hs = parse_hunks(diff or "")
    out = []
    for hk in reversed(hs):
        out.append({"old_start": hk["new_start"], "new_start": hk["old_start"], "hint_start": hk["new_start"],
                    "header": hk["header"],
                    "lines": [({"+": "-", "-": "+"}.get(t, t), b) for t, b in hk["lines"]]})
    return out


def apply_hunks(lines: list[str], hunks) -> list[str] | None:
    """Apply hunks in order. Earlier hunks shift later ones, so the position of hunk k in the partly
    patched text is its new-side start (for reversed hunks the caller swapped the starts and applies
    them last-to-first, where the old-side start is already right)."""
    for hk in hunks:
        pattern = [b for t, b in hk["lines"] if t in " -"]
        pos = locate(lines, pattern, hk.get("hint_start", hk["new_start"]) - 1)
        if pos is None:
            return None
        new, i = lines[:pos], pos
        for t, b in hk["lines"]:
            if t == " ":
                new.append(lines[i]); i += 1
            elif t == "-":
                i += 1
            else:
                new.append(b)
        lines = new + lines[i:]
    return lines


def read_final(ws: Path, store: Store) -> dict:
    st = {}
    for root, dirs, files in os.walk(ws):
        dirs[:] = [d for d in dirs if d not in SKIP_PARTS and not d.endswith(".egg-info")]
        for f in files:
            full = Path(root) / f
            rel = str(full.relative_to(ws))
            if skipped(rel) or full.is_symlink():
                continue
            try:
                st[rel] = store.put(full.read_bytes())
            except OSError:
                continue
    return st


def build_cell(cell: dict, outroot: Path, grid_min: float) -> dict:
    key = cell["key"]
    out = outroot / "cells" / key.replace("/", "__")
    out.mkdir(parents=True, exist_ok=True)
    trial = Path(cell["trial"])
    evp = out / "events_full.jsonl"
    if not evp.exists():
        subprocess.run([sys.executable, str(HERE / "parse_codex_rollout.py"), str(trial), str(evp),
                        "--cell-id", key, "--with-bodies", "--profile", PROFILE], check=True, capture_output=True)
    events = [json.loads(l) for l in evp.read_text().splitlines() if l.strip()]
    events.sort(key=lambda e: e["seq"])
    store = Store()
    final = read_final(trial / "artifacts" / "workspace", store)

    # ---------------- forward
    state: dict[str, str] = {p: ABSENT for p in final}
    init: dict[str, str] = {}
    if PROFILE == "programbench":
        for p, b in pb_initial(cell).items():
            init[p] = store.put(b)
    else:
        init = {p: final[p] for p in INITIAL if p in final}
    state.update(init)
    fwd_pre: list[dict] = []    # per event: {path: state before}
    fwd_post: list[dict] = []   # per event: {path: state after}
    stats = {"patch_events": 0, "patch_failed_events": 0, "hunk_fail": 0, "shell_events_with_effects": 0,
             "shell_unknown_files": 0, "exact_shell_writes": 0}
    for e in events:
        eff: dict[str, str] = {}
        if e.get("patch"):
            stats["patch_events"] += 1
            cops = []
            if e.get("cmd_text"):
                cmd = "\n".join(e["cmd_text"]) if isinstance(e["cmd_text"], list) else str(e["cmd_text"])
                for t in extract_input_patches(cmd):
                    cops += parse_codex_patch(t)
            codex_by_path = {}
            for o in cops:
                if o["type"] == "update":
                    # one patch may update the same file in several sections: concatenate chunks in order
                    # (Codex's own patch_apply_end record keeps only the last section)
                    codex_by_path.setdefault(o["path"], {"chunks": [], "sections": []})
                    codex_by_path[o["path"]]["sections"].append(o["chunks"])
            e["_codex_ops"] = codex_by_path
            if e.get("patch_ok") is False:
                stats["patch_failed_events"] += 1
            else:
                for ch in e["patch"]:
                    p, typ = wpath(ch["path"]), ch.get("type")
                    if p is None:
                        continue
                    cur = eff.get(p, state.get(p, ABSENT))
                    if typ == "add":
                        eff[p] = store.put((ch.get("content") or "").encode("utf-8", "surrogateescape"))
                    elif typ == "delete":
                        eff[p] = ABSENT
                    elif typ == "update":
                        if known(cur) and cur != ABSENT:
                            base = store.lines(cur)
                            new = apply_hunks(base, parse_hunks(ch.get("unified_diff") or ""))
                            cop = e["_codex_ops"].get(p)
                            alt = base if cop else None
                            for sec in (cop["sections"] if cop else []):
                                alt = apply_codex_update(alt, sec) if alt is not None else None
                            if new is None and alt is not None:
                                new = alt
                                stats["codex_fallback"] = stats.get("codex_fallback", 0) + 1
                            elif new is not None and alt is not None and norm_text(new) != norm_text(alt):
                                # the recorded diff dropped or misplaced a hunk: trust the agent's input patch
                                new = alt
                                stats["codex_override"] = stats.get("codex_override", 0) + 1
                            if new is None:
                                stats["hunk_fail"] += 1
                                eff[p] = UNKNOWN
                            else:
                                eff[p] = store.put_lines(new)
                        else:
                            eff[p] = UNKNOWN
                        mv = wpath(ch.get("move_path"))
                        if mv and mv != p:
                            eff[mv] = eff[p]
                            eff[p] = ABSENT
        elif e.get("kind") == "call" and e.get("cmd_text") and e.get("cmd_head") != "apply_patch":
            cmd = "\n".join(e["cmd_text"]) if isinstance(e["cmd_text"], list) else str(e["cmd_text"])
            eff = classify(cmd, state, store, e.get("writes") or [])
            if eff:
                stats["shell_events_with_effects"] += 1
                stats["shell_unknown_files"] += sum(1 for v in eff.values() if v == UNKNOWN)
                stats["exact_shell_writes"] += sum(1 for v in eff.values() if v not in (UNKNOWN, ABSENT))
        eff = {p: v for p, v in eff.items() if not skipped(p)}
        fwd_pre.append({p: state.get(p, ABSENT) for p in eff})
        for p, v in eff.items():
            state[p] = v
        fwd_post.append(eff)

    # files present at the end that no event wrote: creation time unknown
    written = set().union(*[set(x) for x in fwd_post]) if fwd_post else set()
    untracked = [p for p in final if p not in written and p not in init]
    # initial files changed by an untracked write count as untracked too
    untracked += [p for p in init if p in final and p not in written and final[p] != init[p]]
    # an untracked file whose path matches a write the parser saw (shell variables as wildcards) or whose
    # directory a command mentions is assumed created at the first such event with its final content
    import fnmatch
    created_at: dict[str, int] = {}
    pats = []
    for i, e in enumerate(events):
        ws_ = [re.sub(r"\$\{?\w+\}?", "*", w) for w in (e.get("writes") or [])]
        cmd = "\n".join(e["cmd_text"]) if isinstance(e.get("cmd_text"), list) else str(e.get("cmd_text") or "")
        pats.append((ws_, cmd))
    for p in untracked:
        if not relevant(p):
            continue
        d = os.path.dirname(p)
        for i, (ws_, cmd) in enumerate(pats):
            if any(fnmatch.fnmatch(p, w) for w in ws_) or (d and (d + "/") in cmd) or p in cmd:
                created_at[p] = i
                break
    stats["untracked_assumed_created"] = len(created_at)
    # forward end vs real final
    fwd_mismatch = sorted(p for p in set(final) | set(state)
                          if relevant(p) and known(state.get(p, ABSENT)) and state.get(p, ABSENT) != final.get(p, ABSENT))
    fwd_unknown_end = sorted(p for p in state if relevant(p) and state[p] == UNKNOWN)

    # ---------------- backward
    bstate: dict[str, str] = {p: final.get(p, ABSENT) for p in set(final) | set(state)}
    for p in untracked:
        bstate[p] = final[p]
    bwd_post: list[dict] = [None] * len(events)
    bwd_unknown_events = 0
    for i in range(len(events) - 1, -1, -1):
        e, eff = events[i], fwd_post[i]
        if not eff:
            bwd_post[i] = {}
            continue
        bwd_post[i] = {p: bstate.get(p, ABSENT) for p in eff}
        pre = {}
        if e.get("patch") and e.get("patch_ok") is not False:
            for ch in reversed(e["patch"]):
                p, typ = wpath(ch["path"]), ch.get("type")
                if p is None or skipped(p):
                    continue
                if typ == "update":
                    mv = wpath(ch.get("move_path"))
                    after = bstate.get(mv or p, ABSENT)
                    if known(after) and after != ABSENT:
                        al = store.lines(after)
                        prev = apply_hunks(al, rev_hunks(ch.get("unified_diff") or ""))
                        cop = (e.get("_codex_ops") or {}).get(p)
                        alt = al if cop else None
                        for sec in (reversed(cop["sections"]) if cop else []):
                            alt = apply_codex_update(alt, sec, reverse=True) if alt is not None else None
                        if prev is None or (alt is not None and norm_text(prev) != norm_text(alt)
                                            and fwd_post[i].get(p) not in (UNKNOWN, None)
                                            and norm_text(store.lines(fwd_post[i][p])) == norm_text(al)):
                            prev = alt if alt is not None else prev
                        pre[p] = store.put_lines(prev) if prev is not None else UNKNOWN
                    else:
                        pre[p] = UNKNOWN
                    if mv and mv != p:
                        pre[mv] = fwd_pre[i].get(mv, ABSENT)
                else:  # add / delete: prior state is not a function of the later one
                    pre[p] = fwd_pre[i].get(p, UNKNOWN)
        else:
            for p, v in eff.items():
                pre[p] = UNKNOWN if v == UNKNOWN else fwd_pre[i].get(p, UNKNOWN)
        if any(v == UNKNOWN for v in pre.values()):
            bwd_unknown_events += 1
        for p, v in pre.items():
            bstate[p] = v
    # untracked files: absent at t0 (initial workspace), unknown in between, final at the end

    # ---------------- combine, per file timeline of (event index, state)
    fwd_mismatch_set = set(fwd_mismatch)
    timeline: dict[str, list] = {}
    disagreements = 0
    disagreements_content = 0

    dis_list = []
    for i, eff in enumerate(fwd_post):
        for p in eff:
            f, b = eff[p], bwd_post[i].get(p, UNKNOWN)
            # forward is primary when it reproduces the real final file; backward fills its unknowns
            # (backward reverse-application misplaces zero-context insertions, see fidelity notes)
            prefer_b = p in fwd_mismatch_set
            c = (b if known(b) else f) if prefer_b else (f if known(f) else b)
            if known(b):
                if known(f) and f != b:
                    disagreements += 1
                    fb = [f, b]
                    if ABSENT in fb or norm_text(store.lines(f)) != norm_text(store.lines(b)):
                        disagreements_content += 1
                        dis_list.append({"event": i, "seq": events[i]["seq"], "path": p,
                                         "fwd": f if f in (ABSENT, UNKNOWN) else len(store.lines(f)),
                                         "bwd": b if b in (ABSENT, UNKNOWN) else len(store.lines(b)),
                                         "diff": "" if ABSENT in (f, b) else "".join(__import__("difflib").unified_diff(
                                             store.lines(f), store.lines(b), "fwd", "bwd", lineterm="\n", n=0))[:600]})
            timeline.setdefault(p, []).append((i, c))
    universe = sorted(set(final) | set(timeline))

    def at(p: str, idx: int):
        """combined state of p after event idx (idx = -1: t0)."""
        if p in created_at:
            return final[p] if idx >= created_at[p] else init.get(p, ABSENT)
        if p in untracked:
            return final[p] if idx >= len(events) - 1 else (init.get(p, ABSENT) if idx < 0 else UNKNOWN)
        tl = timeline.get(p)
        s = init.get(p, ABSENT)
        if tl:
            for j, c in tl:
                if j > idx:
                    break
                s = c
        return s

    def bracket(p: str, idx: int):
        tl = timeline.get(p, [])
        lo = init.get(p, ABSENT)
        for j, c in tl:
            if j > idx:
                break
            if known(c):
                lo = c
        hi = final.get(p, ABSENT)
        for j, c in tl:
            if j > idx and known(c):
                hi = c
                break
        return lo, hi

    # ---------------- grid
    tmain = [ts(e["t"]) for e in events if e.get("t") and e.get("actor") == "main"]
    tall = [ts(e["t"]) if e.get("t") else None for e in events]
    t0 = min(tmain) if tmain else min(t for t in tall if t)
    tend = max(t for t in tall if t)
    grid = []
    g = 0.0
    while t0 + g * 60 < tend:
        grid.append(g)
        g += grid_min
    grid.append(round((tend - t0) / 60, 2))
    snaps = []
    for gm in grid:
        cut = t0 + gm * 60 + 1e-6
        idx = -1
        for i, t in enumerate(tall):
            if t is not None and t <= cut:
                idx = i
        files, unk = {}, []
        for p in universe:
            s = at(p, idx)
            if s == UNKNOWN:
                if relevant(p):
                    unk.append(p)
                else:
                    s = final.get(p, ABSENT)
            files[p] = s
        variants = {}
        if not unk:
            variants["x"] = {p: s for p, s in files.items() if s != ABSENT}
        else:
            lo, hi = dict(files), dict(files)
            for p in unk:
                lo[p], hi[p] = bracket(p, idx)
            variants["lo"] = {p: s for p, s in lo.items() if s != ABSENT}
            variants["hi"] = {p: s for p, s in hi.items() if s != ABSENT}
        vk = {}
        for name, fs in variants.items():
            tree = h(json.dumps(sorted((p, s) for p, s in fs.items() if relevant(p) or p in init)).encode())
            vk[name] = tree
            sp = out / "trees" / f"{tree}.json"
            if not sp.exists():
                sp.parent.mkdir(exist_ok=True)
                sp.write_text(json.dumps(fs))
        snaps.append({"t_min": gm, "event_idx": idx, "n_events": idx + 1, "unknown_files": unk, "trees": vk})
    # blobs needed by any tree
    need = set()
    for sp in (out / "trees").glob("*.json"):
        need |= set(json.loads(sp.read_text()).values())
    bdir = out / "blobs"
    bdir.mkdir(exist_ok=True)
    for k in need:
        bp = bdir / k
        if not bp.exists():
            bp.write_bytes(store.blobs[k])

    # ---------------- cost
    cost = cost_curve(trial, t0, grid)

    fidelity = {
        "events": len(events), **stats, "untracked_final_files": [p for p in untracked if relevant(p) and p not in created_at],
        "untracked_assumed": sorted(created_at)[:50],
        "forward_end_mismatch": fwd_mismatch, "forward_end_unknown": fwd_unknown_end,
        "backward_events_with_unknown_prestate": bwd_unknown_events,
        "fwd_bwd_disagreements": disagreements, "fwd_bwd_content_disagreements": disagreements_content, "disagreement_detail": dis_list[:50],
        "snapshots": len(snaps), "inexact_snapshots": sum(1 for s in snaps if s["unknown_files"]),
        "max_unknown_files": max((len(s["unknown_files"]) for s in snaps), default=0),
        "distinct_trees": len({t for s in snaps for t in s["trees"].values()}),
    }
    meta = {**cell, "t0": t0, "t_end": tend, "duration_min": round((tend - t0) / 60, 2), "grid_min": grid_min,
            "snapshots": snaps, "cost": cost, "fidelity": fidelity}
    (out / "cell.json").write_text(json.dumps(meta, indent=1))
    return meta


# ----------------------------------------------------------------------------------------------
# ProgramBench profile
_pb_init_cache: dict = {}


def pb_env_image(ds: Path) -> str:
    return re.search(r"^FROM\s+(\S+)", (ds / "environment" / "Dockerfile").read_text(), re.M).group(1)


def pb_initial(cell: dict) -> dict:
    """{path: bytes} of the task environment image's /workspace (without the reference binary and .git)."""
    ds = Path(cell["dataset"])
    if ds.name in _pb_init_cache:
        return _pb_init_cache[ds.name]
    img = pb_env_image(ds)
    tar = subprocess.run(["docker", "run", "--rm", "--entrypoint", "tar", img, "-C", "/workspace", "-cf", "-",
                          "--exclude=./executable", "--exclude=./.git", "."], capture_output=True, check=True).stdout
    import io, tarfile
    out = {}
    with tarfile.open(fileobj=io.BytesIO(tar)) as tf:
        for m in tf.getmembers():
            if m.isfile():
                p = os.path.normpath(m.name)
                if not skipped(p):
                    out[p] = tf.extractfile(m).read()
    _pb_init_cache[ds.name] = out
    return out


def pb_verifier_image(ds: Path) -> str:
    hh = hashlib.sha256((ds / "tests" / "Dockerfile").read_bytes()).hexdigest()[:12]
    tag = f"replay-pb-verifier-{ds.name.lower()}:{hh}"
    with _lock:
        if subprocess.run(["docker", "image", "inspect", tag], capture_output=True).returncode != 0:
            subprocess.run(["docker", "build", "-q", "-t", tag, str(ds / "tests")], check=True, capture_output=True)
    return tag


def score_tree_pb(cell: dict, cdir: Path, tree: str, cpus: int, timeout: int):
    """Same procedure as the curve lane's eval_snapshot_direct.sh: the task's own tests/test.sh
    (programbench_evaluator.py) in the task's verifier image, workspace mounted, no reference binary."""
    res_p = cdir / "scores" / f"{tree}.json"
    if res_p.exists():
        return
    ds = Path(cell["dataset"])
    image = pb_verifier_image(ds)
    fs = json.loads((cdir / "trees" / f"{tree}.json").read_text())
    tmp = Path(os.environ.get("TMPDIR", "<DATA>/tmp"))
    work = Path(tempfile.mkdtemp(prefix="replay-pb.", dir=tmp))
    ws, lg = work / "workspace", work / "verifier"
    ws.mkdir(); lg.mkdir()
    t_start = time.time()
    try:
        for p, k in fs.items():
            dst = ws / p
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes((cdir / "blobs" / k).read_bytes())
            if p.endswith(".sh") or p == "compile.sh":
                dst.chmod(0o755)
        name = f"replay-pb-{tree}-{os.getpid()}-{threading.get_ident() % 100000}"
        cmd = ["timeout", "--signal=KILL", str(timeout), "docker", "run", "--rm", "--name", name,
               "--cpus", str(cpus), "--memory", "16g",
               "-v", f"{ws}:/workspace", "-v", f"{ds / 'tests'}:/tests:ro", "-v", f"{lg}:/logs/verifier",
               "-e", "PROGRAMBENCH_SCRIPT_PTY=1", "-e", "PYTEST_XDIST_AUTO_NUM_WORKERS=4",
               "-e", "OPENBLAS_NUM_THREADS=1", "-e", "OMP_NUM_THREADS=1",
               "--entrypoint", "bash", image, "-c", "cd /workspace && bash /tests/test.sh"]
        p = subprocess.run(cmd, capture_output=True)
        timed_out = p.returncode in (137, -9, 124)
        if timed_out:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        subprocess.run(["docker", "run", "--rm", "-v", f"{work}:/o", "--entrypoint", "bash", image, "-c",
                        f"chown -R {os.getuid()}:{os.getgid()} /o"], capture_output=True)

        def L(n):
            try:
                return json.loads((lg / n).read_text())
            except Exception:
                return {}
        d, e = L("harbor_diagnostics.json"), L("programbench_eval.json")
        n_tests = d.get("n_tests") or int(re.search(r"^test_count = (\d+)", (ds / "task.toml").read_text(), re.M).group(1))
        n = d.get("n_passed")
        ec = e.get("error_code") or ("verifier_timeout" if timed_out else (None if n is not None else "no_result"))
        row = {"tree": tree, "n_tests": n_tests, "n_passed": n or 0, "n_passed_adjusted": n or 0,
               "official_rerun_n_passed": n or 0, "error_code": ec,
               "branch_errors": list((e.get("test_branch_errors") or {}).keys()),
               "docker_rc": p.returncode, "image": image, "seconds": round(time.time() - t_start, 1)}
        res_p.parent.mkdir(exist_ok=True)
        tmpf = res_p.with_suffix(".tmp")
        tmpf.write_text(json.dumps(row, indent=1))
        tmpf.replace(res_p)
        log(f"{cell['key']} {tree}: {row['n_passed']}/{n_tests} {ec or ''} ({row['seconds']} s)")
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ----------------------------------------------------------------------------------------------
def cost_curve(trial: Path, t0: float, grid: list[float]) -> dict:
    files = sorted(glob.glob(str(trial / "agent" / "sessions" / "**" / "rollout-*.jsonl"), recursive=True))
    rows_all = []
    per_thread = []
    for f in files:
        rows = [json.loads(l) for l in open(f, errors="replace") if l.strip()]
        meta = rows[0].get("payload", {}) if rows else {}
        child = bool(meta.get("forked_from_id") or meta.get("parent_thread_id"))
        start = 0
        if child:
            for i, r in enumerate(rows):
                if r.get("type") == "thread_settings_applied" or (r.get("payload") or {}).get("type") == "thread_settings_applied":
                    start = i + 1
                    break
        model = None
        for r in rows[start:] + rows[:start]:
            if r.get("type") == "turn_context":
                model = (r.get("payload") or {}).get("model")
                if model:
                    break
        last_total = None
        n = 0
        for r in rows[start:]:
            p = r.get("payload") or {}
            if p.get("type") != "token_count" or not p.get("info"):
                continue
            tot = (p["info"].get("total_token_usage") or {}).get("total_tokens")
            if tot is None or tot == last_total:
                continue
            last_total = tot
            u = p["info"].get("last_token_usage") or {}
            inp, cin, outp = u.get("input_tokens", 0), u.get("cached_input_tokens", 0), u.get("output_tokens", 0)
            pr = PRICES.get(model or "gpt-5.6-sol") or PRICES["gpt-5.6-sol"]
            mi, mo = (2.0, 1.5) if inp > 272_000 else (1.0, 1.0)
            usd = ((inp - cin) * pr[0] * mi + cin * pr[1] * mi + outp * pr[2] * mo) / 1e6
            rows_all.append((ts(r["timestamp"]), "children" if child else "main", usd, inp, cin, outp))
            n += 1
        per_thread.append({"file": os.path.basename(f), "child": child, "model": model, "responses": n})
    rows_all.sort()
    curve = []
    for gm in grid:
        cut = t0 + gm * 60 + 1e-6
        m = sum(r[2] for r in rows_all if r[0] <= cut and r[1] == "main")
        c = sum(r[2] for r in rows_all if r[0] <= cut and r[1] == "children")
        curve.append({"t_min": gm, "usd_main": round(m, 4), "usd_children": round(c, 4), "usd": round(m + c, 4)})
    tot = {"usd": round(sum(r[2] for r in rows_all), 4), "input": sum(r[3] for r in rows_all),
           "cached_input": sum(r[4] for r in rows_all), "output": sum(r[5] for r in rows_all)}
    return {"curve": curve, "total": tot, "threads": per_thread}


# ----------------------------------------------------------------------------------------------
_iso = None
_lock = threading.Lock()


_iso_lock = threading.Lock()


def iso():
    global _iso
    with _iso_lock:
        return _load_iso()


def _load_iso():
    global _iso
    if _iso is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("iso_rescore", str(HERE / "iso_rescore.py"))
        _iso = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_iso)
    return _iso


def log(msg: str):
    with _lock:
        print(time.strftime("%H:%M:%S"), msg, flush=True)


def score_tree(cell: dict, cdir: Path, tree: str, cpus: int, timeout: int, file_timeout: int):
    res_p = cdir / "scores" / f"{tree}.json"
    if res_p.exists():
        return
    m = iso()
    ds = Path(cell["dataset"])
    denom = m.denominator(ds)
    image = m.ensure_image(ds)
    fs = json.loads((cdir / "trees" / f"{tree}.json").read_text())
    tmp = Path(os.environ.get("TMPDIR", "<DATA>/tmp"))
    ws = Path(tempfile.mkdtemp(prefix="replay-ws.", dir=tmp))
    lg = Path(tempfile.mkdtemp(prefix="replay-log.", dir=tmp))
    t_start = time.time()
    try:
        for p, k in fs.items():
            dst = ws / p
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes((cdir / "blobs" / k).read_bytes())
        subprocess.run(["chmod", "-R", "a+rwX", str(ws), str(lg)], check=False)
        p = m.run_container(image, ws, lg, m.pytest_command(ds), cpus, timeout, file_timeout)
        res_in = {}
        if (lg / "out" / "inner.json").exists():
            res_in = json.loads((lg / "out" / "inner.json").read_text())
        row = m.build_row(res_in, denom, None, None, None, p)
        row.pop("files", None)
        row["tree"] = tree
        row["image"] = image
        row["seconds"] = round(time.time() - t_start, 1)
        res_p.parent.mkdir(exist_ok=True)
        tmpf = res_p.with_suffix(".tmp")
        tmpf.write_text(json.dumps(row, indent=1))
        tmpf.replace(res_p)
        log(f"{cell['key']} {tree}: official {row.get('official_rerun_n_passed')} adjusted {row.get('n_passed_adjusted')}"
            f" /{denom} ({row['seconds']} s)")
    finally:
        shutil.rmtree(ws, ignore_errors=True)
        shutil.rmtree(lg, ignore_errors=True)


def cmd_score(a):
    cells = json.loads(a.cells.read_text())
    jobs = []
    for c in cells:
        cdir = a.out / "cells" / c["key"].replace("/", "__")
        meta = json.loads((cdir / "cell.json").read_text())
        seen = set()
        # score the final tree first, then others in time order
        order = [meta["snapshots"][-1]] + meta["snapshots"][:-1]
        for s in order:
            for t in s["trees"].values():
                if t not in seen and not (cdir / "scores" / f"{t}.json").exists():
                    seen.add(t)
                    jobs.append((c, cdir, t))
    log(f"{len(jobs)} trees to score, P={a.P}")
    with ThreadPoolExecutor(a.P) as ex:
        futs = [ex.submit(score_tree_pb, c, cdir, t, a.cpus, a.timeout) if PROFILE == "programbench"
                else ex.submit(score_tree, c, cdir, t, a.cpus, a.timeout, a.file_timeout) for c, cdir, t in jobs]
        for f in futs:
            try:
                f.result()
            except Exception as e:
                log(f"ERROR {e!r}")


def cmd_build(a):
    load_prices(a.pricing)
    cells = json.loads(a.cells.read_text())
    for c in cells:
        try:
            m = build_cell(c, a.out, a.grid_min)
            f = m["fidelity"]
            log(f"{c['key']}: {m['duration_min']} min, {f['snapshots']} snaps ({f['inexact_snapshots']} inexact, "
                f"{f['distinct_trees']} trees); fwd-end mismatch {len(f['forward_end_mismatch'])}, "
                f"unknown-at-end {len(f['forward_end_unknown'])}, disagreements {f['fwd_bwd_disagreements']}, "
                f"untracked {len(f['untracked_final_files'])}; cost ${m['cost']['total']['usd']}")
        except Exception as e:
            log(f"BUILD ERROR {c['key']}: {e!r}")


def cmd_collect(a):
    cells = json.loads(a.cells.read_text())
    out = []
    for c in cells:
        cdir = a.out / "cells" / c["key"].replace("/", "__")
        if not (cdir / "cell.json").exists():
            continue
        meta = json.loads((cdir / "cell.json").read_text())
        pts = []
        for s, cc in zip(meta["snapshots"], meta["cost"]["curve"]):
            vals = {}
            for name, t in s["trees"].items():
                rp = cdir / "scores" / f"{t}.json"
                if rp.exists():
                    r = json.loads(rp.read_text())
                    vals[name] = r
            if len(vals) < len(s["trees"]):
                pts.append({"t_min": s["t_min"], "pending": True, **{k: cc[k] for k in ("usd", "usd_main", "usd_children")}})
                continue
            den = next(iter(vals.values()))["n_tests"]
            adj = [v.get("n_passed_adjusted") for v in vals.values()]
            off = [v.get("official_rerun_n_passed") for v in vals.values()]
            adj = [x if x is not None else 0 for x in adj]
            off = [x if x is not None else 0 for x in off]
            pts.append({"t_min": s["t_min"], "exact": len(vals) == 1, "n_tests": den,
                        "adj_lo": min(adj), "adj_hi": max(adj), "off_lo": min(off), "off_hi": max(off),
                        "score_lo": min(adj) / den, "score_hi": max(adj) / den,
                        "unknown_files": s["unknown_files"],
                        **{k: cc[k] for k in ("usd", "usd_main", "usd_children")}})
        rec = {k: meta[k] for k in ("key", "task", "arm", "rep", "job", "duration_min", "grid_min")}
        rec["official_reward"] = c.get("reward")
        rec["fidelity"] = meta["fidelity"]
        rec["cost_total"] = meta["cost"]["total"]
        rec["threads"] = len(meta["cost"]["threads"])
        rec["points"] = pts
        out.append(rec)
    json.dump(out, sys.stdout, indent=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "score", "collect"])
    ap.add_argument("--cells", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--grid-min", type=float, default=5.0)
    ap.add_argument("--pricing", type=Path, default=HERE / "model-pricing-20260828.json")
    ap.add_argument("-P", type=int, default=4)
    ap.add_argument("--cpus", type=int, default=8)
    ap.add_argument("--timeout", type=int, default=1200)
    ap.add_argument("--file-timeout", type=int, default=300)
    ap.add_argument("--profile", choices=["nl2repo", "programbench"], default="nl2repo")
    a = ap.parse_args()
    global PROFILE
    PROFILE = a.profile
    {"build": cmd_build, "score": cmd_score, "collect": cmd_collect}[a.cmd](a)


if __name__ == "__main__":
    main()
