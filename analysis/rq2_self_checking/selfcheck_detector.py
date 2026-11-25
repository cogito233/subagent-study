#!/usr/bin/env python3
"""Differential-test detector, variant v6 (2026-10-22, analysis only).  A local subclass of detector_v4.V4Detector;
detector_v3 / detector_v4 / scripts/traj are not edited.  Used only through selfcheck_v6_20261022.py.

Why: reading the zero cells of Table 5 by hand (GPT-6 Sol Single-Probe delta / doxygen / stgit / ffmpeg, GPT-6 Sol
Single ffmpeg) shows the dominant GPT-6 / GPT-6.1 Sol checking pattern is record-then-replay: the agent runs the
reference on a list of inputs and saves its outputs (observations/*.out, .probes/*.out, /tmp/stgprobe/*, data/*.txt,
/tmp/delta-cases.json), builds its own program onto ./executable, and later reruns the same inputs on its program and
compares (cmp / diff / == against the saved files).  The reference and the agent's program run on the same input, but in
different commands, so v3 (both in one command) never sees it; v4 (b) catches part of it.

Every v3 comparison is kept (a v3 detector runs alongside and is OR-ed in; only (h), which also corrects that v3
detector's reference state, can remove one: 1 of 203 runs, GPT-6 Sol Single-Continue delta 43 -> 42).
What v6 changes against v4 (v4's (a) scripts, (c) aliases, (d) own spellings and (e) compile.sh <path> are kept; v4's
(b) stored-output rule is dropped, because it matches a stored-output directory and a comparison token anywhere on the
same line -- e.g. `sed -i 's/... != "3306"/...' main.go; ./compile.sh; (cd /tmp/skeema-probes/empty; /workspace/executable
init ...)` -- and is replaced by (g)):
  (f) ../executable (any number of ../) is ./executable seen from a subdirectory of the workspace: the reference before
      the overwrite, the agent's program after it (GPT-6 Sol runs its probe and replay scripts from .probes/).
  (g) stored-output replay, by location.  Every command that runs the reference (with the bodies of the scripts it runs)
      records where it saved outputs: the static part of each redirect / tee / -o target (for a $-path its directory),
      resolved against the directory the command cd'd into; when the target is a bare $-name ("$name.out") the cd
      directory itself.  A later command that runs the agent's program, contains a comparison token (cmp, diff other than
      git diff, filecmp, ==, !=, assert, mismatch, PASS / FAIL, expected), and, in its text or in the scripts it runs,
      either has a cmp / diff command (not an argument of the programs) with a path argument inside one of these
      locations, or a Python read (open / read_text / read_bytes / json.load / Path(...)) of such a path (paths resolved
      against the command's cd, subshells scoped), or of one of v4's stored reference files, and does not itself write
      that path, is a differential test.  Locations that are the task's own inputs (assets/, examples/, etc/, manual/, docs/) and bare
      /tmp, /workspace, /dev are excluded.
  (h) a compile.sh run that the shell reports as missing ("compile.sh: No such file or directory" in the call's output)
      does not replace the reference.  GPT-6 Sol often writes files with `apply_patch <<'PATCH'` inside exec_command,
      where no apply_patch command exists; the adapter still records the patch, so v3 flips ./executable to the agent's
      program although compile.sh was never written, and the agent's later `./executable` vs `python3 tuc.py`
      comparisons count as own-only (GPT-6 Sol Single on tuc).  Applied to the v3 detector that runs alongside too.
"""
import os, re, sys

D = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, D)
import detector_v4 as DV4  # noqa: E402
DV3, LS, A = DV4.DV3, DV4.LS, DV4.A

UP_EXE = r"(?:\.\./)+executable"
UP_EXE_RE = re.compile(r"(?<![\w/.-])" + UP_EXE + r"(?![\w.-])")
CMP6 = re.compile(r"\bcmp\b|\bdiff\b|filecmp|(?<![=!<>])==(?!=)|!=|\bassert|mismatch|\bPASS\b|\bFAIL|\bexpected|\bEXPECT", re.I)
GIT_DIFF = re.compile(r"\bgit\s+(?:-C\s+\S+\s+)?diff\b[^\n;&|]*")
REDIR = re.compile(r"(?<![<&])(?:\d?>{1,2}|\btee\s+(?:-a\s+)?|\s-o\s*|--output(?:-file)?[=\s])\s*['\"]?([^\s;&|'\")]+)")
CD = re.compile(r"(?:^|[\s;&|(])cd\s+['\"]?([^\s;&|'\")]+)")
SHIPPED = re.compile(r"^(?:assets|examples?|etc|manual|docs?|testdata|fixtures?|tests?/data)(?:/|$)")
CMP_HEAD = re.compile(r"^\s*(?:(?:if|then|do|else|elif|while|until|!|\(|\{|time)\s*)*(?:cmp|diff)\s|[$<]\(\s*(?:cmp|diff)\s")
GENERIC = {"", ".", "..", "/", "/tmp", "/workspace", "workspace", "~"}


def norm(p):
    return DV4.norm(p).rstrip("/")


def join(cwd, p):
    if p.startswith("/") or not cwd:
        return p
    parts = [x for x in (cwd.rstrip("/") + "/" + p).split("/")]
    out = []
    for x in parts:
        if x == "..":
            if out and out[-1] not in ("", ".."):
                out.pop()
            else:
                out.append(x)
        elif x != ".":
            out.append(x)
    return "/".join(out) or "."


class V6Detector(DV4.V4Detector):
    def __init__(self, events, task):
        super().__init__(events, task)
        self.v6_locs = set()
        self.v6_n = 0
        self._v3 = DV3.V3Detector(events, task)     # v6 is a widening of the paper's v3: every v3 comparison stays one

    # (f) ../executable ---------------------------------------------------------------------------------------------
    def ref_re(self):
        r = super().ref_re()
        if self.gold_overwritten:
            return r
        return re.compile(r.pattern[:-1] + "|" + UP_EXE + ")")

    def runs(self, text):
        ref, own, cmpf = super().runs(text)
        if not own and self.gold_overwritten:
            for seg in LS.SEG_SPLIT.split(text):
                if seg.strip() and UP_EXE_RE.search(seg) and A.ls.seg_head(seg) not in DV4.MENTION_HEADS:
                    own = True
                    break
        return ref, own, cmpf

    # (g) locations of stored reference outputs -------------------------------------------------------------------------
    def add_loc(self, target, cwd):
        t = target.strip().strip("'\"")
        if not t or t.startswith(("-", "&", "/dev/", "/proc/")) or re.fullmatch(r"&?\d", t) or DV4.SRC_EXT.search(t):
            return
        if "$" in t or "{" in t or "*" in t:
            pre = re.split(r"[$*{]", t)[0]
            pre = pre[: pre.rfind("/") + 1] if "/" in pre else ""
            loc = join(cwd, pre) if pre else (cwd or "")
        else:
            loc = join(cwd, t)
        loc = norm(loc)
        if loc in GENERIC or SHIPPED.search(loc) or loc.startswith("/tmp/codex") or len(loc) < 4:
            return
        self.v6_locs.add(loc)

    def record_locs(self, text, cwd=None, depth=0):
        rre = self.ref_re()
        text = DV4.expand_vars(text)
        for seg in LS.SEG_SPLIT.split(text):
            if not seg.strip():
                continue
            for m in CD.finditer(seg):
                d = m.group(1)
                if d.startswith("/workspace") or d in ("~", "-"):
                    cwd = None if d.rstrip("/") == "/workspace" else norm(d)
                elif not d.startswith("$") and not d.startswith("\"$(dirname"):
                    cwd = join(cwd, d)
            if A.ls.seg_head(seg) in A.ls.NOT_RUN_HEADS:
                continue
            if rre.search(seg):
                for m in REDIR.finditer(seg):
                    self.add_loc(m.group(1), cwd)
            elif depth < 2:
                for m in DV4.SCRIPT_RUN4.finditer(seg):
                    p = next(g for g in m.groups() if g)
                    b = self.script_body(join(cwd, p)) if cwd else self.script_body(p)
                    if b is None:
                        b = self.script_body(p)
                    if b and rre.search(b):
                        self.record_locs(b, cwd, depth + 1)
                h = DV3.head_token(seg)[0].strip("'\"")
                if h and re.fullmatch(r"(?:\./|/)?[\w./-]*[\w-]\.(?:sh|py)|\./[\w./-]+", h):
                    b = self.script_body(h)
                    if b and rre.search(b):
                        self.record_locs(b, cwd, depth + 1)

    def copy_locs(self, text):
        """copies of stored reference outputs are stored reference outputs: cp / mv / install in a command that names a
        location (directly, or as the list of a for loop) adds the copy's destination (its directory for a $-path)."""
        if not self.v6_locs:
            return
        text = DV4.expand_vars(text)
        if not any(re.search(r"(?<![\w.-])(?:/workspace/|\./)?" + re.escape(l) + r"(?![\w.-])", text) for l in self.v6_locs):
            return
        for seg in LS.SEG_SPLIT.split(text):
            toks = re.sub(r"\$\([^()]*\)", "$X", seg).split()
            if len(toks) < 3 or toks[0] not in ("cp", "mv", "install"):
                continue
            args = [x for x in toks[1:] if not x.startswith("-")]
            if len(args) >= 2:
                dst = args[-1].strip("'\"")
                if not re.fullmatch(r"(?:\./|/workspace/)?executable", dst) and not dst.endswith(".sh"):
                    self.add_loc(dst if "$" in dst or "/" not in dst.rstrip("/") or dst.endswith("/") else dst, None)
                    if "$" not in dst and "/" in dst.rstrip("/"):
                        self.add_loc(dst.rstrip("/").rsplit("/", 1)[0] + "/$x", None)

    def loc_hit(self, path, cwd, written):
        """the stored-output location a path argument points into (resolved against cwd), if any"""
        p = path.strip().strip("'\"")
        if not p or p.startswith("-"):
            return None
        pre = re.split(r"[$*{]", p)[0]
        if pre != p:
            pre = pre[: pre.rfind("/") + 1] if "/" in pre else ""
            if not pre:
                return None
        q = norm(join(cwd, pre) if not pre.startswith("/") else pre)
        if not q or q in GENERIC or q in written:
            return None
        for loc in self.v6_locs | {norm(f) for f in self.ref_files if "/" in f}:
            if q == loc or q.startswith(loc + "/"):
                return loc
        return None

    def names_loc(self, text):
        """a comparison segment (cmp / diff as a command, not an argument of the programs) or a Python read
        (open / read_text / read_bytes / json.load / Path(...)) whose path argument lies in a stored-output location."""
        text = DV4.expand_vars(text)
        written = {norm(join(None, m.group(1).strip("'\""))) for m in REDIR.finditer(text)}
        cwd, stack = None, []
        for line in text.split("\n"):
            py_read = re.search(r"\bopen\(|read_text|read_bytes|json\.load|Path\(|filecmp|readlines|load\(", line)
            if py_read:
                for m in DV4.LIT.finditer(line):
                    hit = self.loc_hit(m.group(1), cwd, written)
                    if hit:
                        return hit
            for seg in re.split(r";|&&|\|\||(?<!\|)\|(?!\|)", line):
                opens = len(re.findall(r"(?:^|\s)\((?!\()", seg))
                stack.extend([cwd] * opens)                  # a subshell: its cd ends at the closing parenthesis
                for m in CD.finditer(seg):
                    d = m.group(1)
                    if d.startswith("/workspace"):
                        cwd = None if d.rstrip("/") == "/workspace" else norm(d)
                    elif not d.startswith("$") and not d.startswith("\"$(dirname"):
                        cwd = join(cwd, d)
                m0 = CMP_HEAD.search(seg)
                if m0 and not re.search(r"\bgit\s+(?:-C\s+\S+\s+)?diff\b", seg):
                    for tok in re.findall(r"[^\s<>()]+", seg[m0.end():]):
                        hit = self.loc_hit(tok, cwd, written)
                        if hit:
                            return hit
                closes = max(0, len(re.findall(r"(?<!\))\)(?!\))", seg)) - len(re.findall(r"\$\(|<\(", seg)) - opens)
                for _ in range(min(closes, len(stack))):
                    cwd = stack.pop()
        return None

    def classify(self, e, mode="pb"):
        prev3, prev = self._v3.gold_overwritten, self.gold_overwritten
        d3 = self._v3.classify(e, mode)
        d = super().classify(e, mode)
        # (h) a compile.sh run the shell reports as missing (GPT-6 Sol: `apply_patch <<'PATCH'` with no apply_patch
        # command on PATH, so compile.sh was never written) does not replace the reference
        out = e.get("_out") or ""
        if e.get("kind") == "call" and re.search(r"compile\.sh: (?:No such file or directory|not found|Permission denied)", out):
            for det, p in ((self._v3, prev3), (self, prev)):
                if det.gold_overwritten and not p:
                    det.gold_overwritten = False
                    det.v3_events.append((e.get("_x"), "compile.sh missing: reference kept", False, ""))
            self.v6_h = getattr(self, "v6_h", 0) + 1
        if d3.get("verify") and not d.get("verify"):
            d = dict(d, verify=True, ref=True, own=True, v6_from_v3=True)
        d = dict(d, v3_verify=bool(d3.get("verify")))
        t = LS.cmd_join(e)
        if e.get("kind") != "call" or not t or "*** Begin Patch" in t or t.lstrip().startswith("const patch"):
            return d
        if d.get("v4") == "stored reference output":     # v4 (b) is replaced by (g): undo it, (g) re-decides below
            d = dict(d, verify=False, v4_dropped=True)
        mtext, used = self.merged(DV3.strip_written_heredocs(t))
        r6, o6, _ = self.runs(mtext)
        if not d.get("verify") and o6 and CMP6.search(GIT_DIFF.sub("", mtext)):
            loc = self.names_loc(mtext)
            if loc:
                d = dict(d, verify=True, own=True, v6_stored=loc)
                self.v6_n += 1
        self.copy_locs(DV3.strip_written_heredocs(t))
        if r6 or d.get("ref"):
            self.record_locs(DV3.strip_written_heredocs(t))
            if r6 and not d.get("ref"):
                d = dict(d, ref=True)
        return d
