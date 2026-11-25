#!/usr/bin/env python3
"""NL2Repo adjusted score: official semantics without cross-test interference.

Why: the official NL2Repo verifier runs ONE pytest process over the whole suite. One test can then
change the verdict of others: it poisons pytest's capture (sqlparse 2026-09-24: cp1251 bytes on
``sys.stdout.buffer``, every later test ERRORs at setup/teardown, 244/461 -> 11/461), leaves a global
singleton reset (sqlparse ``lex.clear()`` without ``default_initialization()``), or kills / hangs the
process (exit 137, timeout -> the whole suite credits 0). In the opposite direction a test can pass
only because another file's collection imported a module as a side effect.

Definition (docs/MEMO_NL2REPO_ADJUSTED_SCORE_20260925.md). Same image, same canonical tests, same
official command and options, same counting regexes, same denominator. Per snapshot:
  n_official        the official single-process count (result.json / diagnostics.json);
  n_passed_file     each test file collected by the official command runs in its own pytest process;
  n_passed_isolated n_passed_file + every node id that did not pass in its file run but passes when run
                    alone (one pytest process per id);
  n_full_only       ids that fail in their file run AND alone (a real failed/error, not skip/xfail), and
                    pass in the official full run: the official output is usable (final summary, no
                    INTERNALERROR) and does not name the id on a FAILED/ERROR line (verbose output: the id
                    is PASSED). They pass only thanks to another test's side effect (adjusted-v2). v1 (the
                    09-25 run) skipped the usability and solo-failure checks, which over-credits crashed
                    runs (tqdm) and skipped ids; --recheck-full-only <outroot> recomputes v1 rows;
  n_passed_adjusted = min(denominator, n_passed_isolated + n_full_only)
                    i.e. a test counts if it passes in the official run, in its file's run, or alone;
                    it is a failure only if it fails in all three contexts. adjusted >= official
                    up to teardown-error double counting (flagged per snapshot).

Method (inside the unchanged official verifier image, same mounts/limits as the official verifier):
  1. run the official /tests/test.sh unchanged (logs to a scratch dir): prepares the workspace exactly
     as the official run and re-derives the official count as a reproducibility check;
  2. ``<official pytest command> --collect-only -q`` gives the id universe and the test files;
  3. per file: official command with its path arguments replaced by the file;
  4. per id that did not pass in 3 (all ids of a file that hung, crashed or had a collection error):
     official command with the path replaced by the id.
File timeout --file-timeout (default 300 s), single-id timeout min(file_timeout, 120 s).

Two input modes (neither touches result.json; outputs are written beside it or under --out):
  curve instances   python3 scripts/nl2repo_isolated_rescore.py [-P 2] [--force] <instance_dir> ...
                    dataset datasets/nl2repo-codex/<instance basename>, image
                    nl2repo-direct-verifier-<task>:v01, snapshots from checkpoints/checkpoint.git,
                    output <instance>/evaluations_direct/<cid>/result_isolated.json (+ isolated/)
  Harbor trials     python3 nl2repo_isolated_rescore.py -P 2 --trials cells.json --out <dir>
                    cells.json: [{"job":..., "trial": <trial dir>, "dataset": <task dataset dir>}, ...];
                    workspace = <trial>/artifacts/workspace; image built from <dataset>/tests/Dockerfile
                    as nl2repo-adjscore-<task>:<hash>; output <out>/<job>/result_isolated.json
  re-derive         --adjust <instance_dir> ... recomputes n_full_only / n_passed_adjusted from saved
                    logs of rows written by the 2026-09-24 version (no docker)
  summary           --summary <instance_dir> ...
  full-only recheck --recheck-full-only <outroot> > rows.jsonl  (v2 full-only rule; prints, writes nothing)
"""
from __future__ import annotations

import argparse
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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PASSED_RE = re.compile(r"(\d+) passed")
FAILED_RE = re.compile(r"(\d+) failed")
ERROR_RE = re.compile(r"(\d+) error")
FINAL_RE = re.compile(r"^(=+ )?.*\b(\d+ (passed|failed|errors?|xfailed|xpassed|skipped|deselected)|no tests ran)\b.* in [0-9.]+s")
ROOTDIR_RE = re.compile(r"^rootdir: (\S+?),?$|^rootdir: (\S+)", re.M)
METHOD = ("official test.sh rerun; n_passed_file = one pytest process per test file collected by the "
          "official command; n_passed_isolated = n_passed_file + ids that did not pass in their file run "
          "but pass alone; n_passed_adjusted = n_passed_isolated + ids that fail in file run and alone but "
          "pass in the official full run (usable official verdicts, real solo failure; adjusted-v2)")
ADJ_VERSION = "adjusted-v2-20260925"  # v1 = the 09-25 run before the full-only fix


def count(text: str) -> dict:
    """The official evaluator's counting, applied to one pytest output."""
    p = f = e = 0
    for line in text.splitlines():
        m = PASSED_RE.search(line)
        if m:
            p += int(m.group(1))
        m = FAILED_RE.search(line)
        if m:
            f += int(m.group(1))
        m = ERROR_RE.search(line)
        if m:
            e += int(m.group(1))
    return {"passed": p, "failed": f, "errors": e, "observed": p + f + e}


def poisoned(text: str) -> bool:
    # per ERROR section, so one capture frame elsewhere does not flag the file
    for sec in re.split(r"\n_{3,} ", text):
        if re.match(r"ERROR at (setup|teardown) of ", sec) and "_pytest/capture.py" in sec:
            return True
    return False


def has_summary(text: str) -> bool:
    return any(FINAL_RE.search(l) for l in text.splitlines())


def final_passed(text: str) -> int:
    """passed count on pytest's LAST summary line only. Used for the per-id pass/fail decision, so a
    nested pytest run printed inside a test (ipytest) cannot make a failing id look recovered."""
    last = [l for l in text.splitlines() if FINAL_RE.search(l)]
    m = PASSED_RE.search(last[-1]) if last else None
    return int(m.group(1)) if m else 0


def heads(text: str) -> list[str]:
    """Targets of the short-summary FAILED/ERROR lines (``FAILED <id> - msg`` / ``ERROR <path>``)."""
    return [l.split(" ", 1)[1].rstrip() for l in text.splitlines()
            if l.startswith(("FAILED ", "ERROR ")) and " " in l]


def match_ids(hs: list[str], ids: list[str]) -> tuple[set[str], set[str]]:
    """-> (ids named on a FAILED/ERROR line, files named as collection errors)."""
    bad, coll = set(), set()
    idset = set(ids)
    for h in hs:
        tgt = h.split(" - ", 1)[0].strip()
        if tgt in idset:
            bad.add(tgt)
            continue
        hit = [i for i in ids if h == i or h.startswith(i + " ")]
        if hit:
            bad.add(max(hit, key=len))
        elif "::" not in tgt.partition("[")[0]:
            coll.add(tgt.split(" ")[0])
    return bad, coll


VERBOSE_RE = re.compile(r"^(\S+::\S+) (PASSED|FAILED|ERROR|SKIPPED|XFAIL|XPASS)\b")


def official_verdicts(text: str) -> tuple[bool, dict[str, str]]:
    """(usable, verbose) for an official full-run output. usable: pytest printed its final summary and
    did not crash (no INTERNALERROR; a crash can drop the short-summary section, so an id missing from
    the FAILED/ERROR lines proves nothing). verbose: per-id verdicts when the canonical addopts carry -v."""
    usable = bool(text) and has_summary(text) and "INTERNALERROR" not in text
    verb = {}
    for l in text.splitlines():
        m = VERBOSE_RE.match(l)
        if m:
            verb[m.group(1)] = m.group(2)
    return usable, verb


def solo_really_failed(block: str) -> bool:
    """The id's solo run ended failed/error (not skipped / xfailed / deselected / nothing collected)."""
    last = [l for l in block.splitlines() if FINAL_RE.search(l)]
    return bool(last) and bool(re.search(r"\d+ (failed|errors?)\b", last[-1]))


def full_only_ids(still: list[str], solo_out: dict[str, str], off_text: str, off_bad: set[str] | None,
                  norm=lambda i: i) -> list[str]:
    """Ids credited as passing ONLY in the official full run (adjusted-v2 rule):
    fail in the file run and alone (``still``), the solo run is a real failure, and the official run
    has usable verdicts that do not name the id (verbose output: the id is PASSED)."""
    usable, verb = official_verdicts(off_text)
    if not usable or off_bad is None:
        return []
    out = []
    for i in still:
        if not solo_really_failed(solo_out.get(i, "")):
            continue
        if verb:
            v = verb.get(i) or next((v for k, v in verb.items() if norm(k) == i), None)
            if v != "PASSED":
                continue
        elif i in off_bad:
            continue
        out.append(i)
    return out


def split_solo_blocks(text: str) -> dict[str, str]:
    """per_test/<file>.txt -> {id: that id's solo-run output} (blocks start with ``$ <cmd> <id>``)."""
    blocks, cur, buf = {}, None, []
    for l in text.splitlines():
        if l.startswith("$ ") and "pytest" in l:
            if cur is not None:
                blocks[cur] = "\n".join(buf)
            cur, buf = shlex.split(l[2:])[-1], []
        else:
            buf.append(l)
    if cur is not None:
        blocks[cur] = "\n".join(buf)
    return blocks


def recheck_full_only(outroot: Path) -> None:
    """Post-hoc correction of n_full_only for --trials outputs written by adjusted-v1 (2026-09-25).

    v1 credited an id as passing in the official full run whenever it was not named on a FAILED/ERROR
    short-summary line. That over-credits (a) runs where pytest crashed with INTERNALERROR and printed no
    short summary (tqdm) and (b) ids that are skipped/xfailed. Recomputed here with full_only_ids() against
    the ORIGINAL official output (<trial>/verifier/command-NN.txt) and the saved solo-run logs.
    Prints one corrected JSON row per cell on stdout; result_isolated.json is not modified."""
    for f in sorted(outroot.glob("*/result_isolated.json")):
        r = json.loads(f.read_text())
        if r.get("n_passed_adjusted") is None or r.get("trial") is None:
            print(json.dumps(r), flush=True)
            continue
        v_dir = Path(r["trial"]) / "verifier"
        cr = [json.loads(l) for l in (v_dir / "command-results.jsonl").read_text().splitlines() if l.strip()]
        idx = [x["index"] for x in cr if x.get("pytest")][0]
        otext = (v_dir / f"command-{idx:02d}.txt").read_text(encoding="utf-8", errors="replace")
        ids = [i for v in r["files"].values() for i in (v.get("still_failing") or [])]
        off_bad = official_failed(otext, ids)
        n_fo, old = 0, r.get("n_full_only") or 0
        for fn, v in r["files"].items():
            stem = re.sub(r"[^A-Za-z0-9_.-]", "_", fn)
            pt = f.parent / "isolated" / "per_test" / f"{stem}.txt"
            solo = split_solo_blocks(pt.read_text(encoding="utf-8", errors="replace")) if pt.exists() else {}
            v["full_only_v1"] = v.get("full_only", [])
            v["full_only"] = full_only_ids(v.get("still_failing") or [], solo, otext, off_bad)
            n_fo += len(v["full_only"])
        r["n_full_only_v1"], r["n_full_only"] = old, n_fo
        r["official_verdicts_usable"] = official_verdicts(otext)[0]
        r["n_passed_adjusted"] = min(r["n_passed_isolated"] + n_fo, r["n_tests"])
        if r.get("official_n_passed") is not None:
            r["adjusted_minus_official"] = r["n_passed_adjusted"] - r["official_n_passed"]
        if r.get("n_tests"):
            r["adjusted_reward"] = r["n_passed_adjusted"] / r["n_tests"]
        r["adjusted_version"] = "adjusted-v2-20260925"
        print(json.dumps(r), flush=True)


def official_failed(text: str, ids: list[str], norm=lambda h: h) -> set[str] | None:
    """ids that did NOT pass in the official full run (None: no verdicts, nothing passed)."""
    if not text or not has_summary(text):
        return None
    bad, coll = match_ids([norm(h) for h in heads(text)], ids)
    for f in coll:
        bad.update(i for i in ids if i.split("::")[0] == f)
    return bad


# ---------------------------------------------------------------- inner (runs inside the container)
def sh(cmd: list[str], timeout: int, **kw) -> tuple[int | None, bytes]:
    """Run in its own process group; on timeout kill the whole group (pytest under sh -lc)."""
    import signal
    p = subprocess.Popen(cmd, cwd="/workspace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         start_new_session=True, **kw)
    try:
        o, _ = p.communicate(timeout=timeout)
        return p.returncode, o
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        o, _ = p.communicate()
        return None, o


def split_cmd(cmd: str) -> tuple[list[str], list[str]]:
    """Official pytest command -> (command without path args, path args). A path arg is a token that
    exists relative to /workspace (after test.sh prepared it) and is not an option value."""
    toks = shlex.split(cmd)
    base, paths = [], []
    for i, t in enumerate(toks):
        prev = toks[i - 1] if i else ""
        if (not t.startswith("-") and i > 0 and not re.fullmatch(r"-[a-zA-Z]", prev)
                and t not in ("-m", "pytest", "python", "python3")
                and (os.path.exists(t) or os.path.exists(os.path.join("/workspace", t)))):
            paths.append(t)
        else:
            base.append(t)
    return base, paths


def norm_id(i: str, rootdir: str) -> str:
    f, sep, rest = i.partition("::")
    for cand in (os.path.join(rootdir, f), os.path.join("/workspace", f)):
        if os.path.exists(cand):
            return os.path.relpath(os.path.normpath(cand), "/workspace") + sep + rest
    return i


def inner(logdir: str, timeout: int, file_timeout: int, pytest_cmd: str) -> None:
    out = Path(logdir)
    (out / "official").mkdir(parents=True, exist_ok=True)
    # 1. official test.sh, unchanged, logging to scratch
    script = Path("/tests/test.sh").read_text().replace("readonly LOG_DIR=/logs/verifier",
                                                         f"readonly LOG_DIR={out}/official")
    Path("/tmp/test_iso.sh").write_text(script)
    rc, _ = sh(["bash", "/tmp/test_iso.sh"], timeout, env=dict(os.environ))
    res = {"official_rerun": None, "files": {}, "pytest_cmd": pytest_cmd}
    cr = out / "official" / "command-results.jsonl"
    rows = [json.loads(l) for l in cr.read_text().splitlines() if l.strip()] if cr.exists() else []
    pyt = [r for r in rows if r.get("pytest")]
    res["installed"] = bool(rows) and all(r.get("exit_code") == 0 for r in rows if not r.get("pytest"))
    o1 = out / "official" / f"command-{(pyt[0]['index'] if pyt else 1):02d}.txt"
    otxt = o1.read_text(encoding="utf-8", errors="replace") if o1.exists() else ""
    if rc is None:  # official suite hung (the official scorer records verifier_timeout = 0)
        res["official_rerun"] = {"passed": 0, "failed": 0, "errors": 0, "observed": 0,
                                 "poisoned": False, "timeout": True}
    elif o1.exists():
        res["official_rerun"] = dict(count(otxt), poisoned=poisoned(otxt),  # no dict "|": py<3.9 images
                                     exit=pyt[0].get("exit_code") if pyt else None, has_summary=has_summary(otxt))
    m = ROOTDIR_RE.search(otxt)
    rootdir = (m.group(1) or m.group(2)).rstrip(",") if m else "/workspace"

    base, paths = split_cmd(pytest_cmd)
    res["base_cmd"], res["path_args"], res["rootdir"] = base, paths, rootdir

    def run(args: list[str], tmo: int) -> str:
        cmd = " ".join(shlex.quote(a) for a in base + args)
        rc, o = sh(["/bin/sh", "-lc", cmd], tmo)
        txt = o.decode("utf-8", errors="replace")
        if rc is None:  # a hung file/test counts 0 passed (no final summary line is printed)
            txt = "ISOLATED_TIMEOUT\n" + "\n".join(l for l in txt.splitlines() if " passed" not in l) + "\n"
        return f"$ {cmd}\n{txt}"

    # 2. id universe as the official command collects it (net verbosity -1 prints one node id per line)
    # (canonical addopts may add -v, e.g. tqdm: add -q until pytest prints node ids)
    verb = sum(t.count("v") for t in base if re.fullmatch(r"-v+", t)) - sum(t.count("q") for t in base if re.fullmatch(r"-q+", t))
    nq = verb + 1  # net extra -q flags (negative: -v flags); canonical addopts may carry -q or -v
    for _ in range(5):
        col = run(paths + ["--collect-only"] + (["-q"] * nq if nq > 0 else ["-v"] * -nq), file_timeout)
        ids, files = [], []
        for l in col.splitlines()[1:]:
            l = l.strip()
            if "::" in l and not l.startswith(("ERROR", "FAILED", "$")) and " " not in l.partition("[")[0]:
                i = norm_id(l, rootdir)
                ids.append(i)
                f = i.split("::")[0]
                if f not in files:
                    files.append(f)
        if ids:
            break
        if re.search(r"^\S+\.py: \d+$", col, re.M):      # verbosity -2: "file.py: N"
            nq -= 1
        elif re.search(r"^\s*<(Module|Dir|Package)", col, re.M):  # verbosity >= 0: tree
            nq += 1
        else:
            break
    (out / "collect.txt").write_text(col)
    for h in heads(col):  # files that fail to collect still get a file run (and count 0)
        tgt = h.split(" - ", 1)[0].split(" ")[0]
        if "::" not in tgt:
            f = norm_id(tgt, rootdir)
            if f not in files and os.path.exists(os.path.join("/workspace", f)):
                files.append(f)
    res["n_collected"] = len(ids)
    off_bad = official_failed(otxt, ids, lambda h: norm_id(h, rootdir)) if rc is not None else None
    res["official_has_verdicts"] = off_bad is not None
    res["official_failed_n"] = None if off_bad is None else len(off_bad)

    from concurrent.futures import ThreadPoolExecutor as TPE
    (out / "files").mkdir(exist_ok=True)
    (out / "per_test").mkdir(exist_ok=True)
    test_timeout = min(file_timeout, 120)
    for rel in files:
        stem = re.sub(r"[^A-Za-z0-9_.-]", "_", rel)
        txt = run([rel], file_timeout)
        (out / "files" / f"{stem}.txt").write_text(txt)
        c = count(txt)
        timed_out = "ISOLATED_TIMEOUT" in txt
        fids = [i for i in ids if i.split("::")[0] == rel]
        m = ROOTDIR_RE.search(txt)
        rd = (m.group(1) or m.group(2)).rstrip(",") if m else rootdir
        hs = [norm_id(h, rd) for h in heads(txt)]
        if timed_out or not has_summary(txt):
            bad = list(fids)  # no verdicts from the file run (hang / crash / kill)
        else:
            b, coll = match_ids(hs, fids)
            bad = list(fids) if rel in coll or any(norm_id(x, rd) == rel for x in coll) else [i for i in fids if i in b]
        with TPE(4) as ex:
            outs = list(ex.map(lambda i: run([i], test_timeout), bad))
        (out / "per_test" / f"{stem}.txt").write_text("".join(outs))
        recovered = [i for i, t in zip(bad, outs) if final_passed(t) >= 1]
        still = [i for i, t in zip(bad, outs) if final_passed(t) < 1]
        full_only = full_only_ids(still, dict(zip(bad, outs)), otxt if rc is not None else "", off_bad,
                                  lambda h: norm_id(h, rootdir))
        res["files"][rel] = {"file_level": c, "poisoned": poisoned(txt), "timeout": timed_out,
                             "n_ids": len(fids), "n_rerun": len(bad), "recovered": recovered,
                             "still_failing": still, "full_only": full_only,
                             "still_poisoned": [i for i, t in zip(bad, outs) if poisoned(t)],
                             "passed": c["passed"] + len(recovered)}
    (out / "inner.json").write_text(json.dumps(res))


# ---------------------------------------------------------------- outer (host)
lock = threading.Lock()


def log(msg: str) -> None:
    with lock:
        print(msg, flush=True)


def checkpoints(inst: Path) -> list[dict]:
    return [json.loads(l) for l in (inst / "checkpoints/checkpoints.jsonl").read_text().splitlines() if l.strip()]


def pytest_command(ds: Path) -> str:
    toml = (ds / "task.toml").read_text()
    m = re.search(r"^official_commands = (\[.*\])$", toml, re.M)
    cmds = json.loads(m.group(1))
    return [c for c in cmds if "pytest" in c][-1]


def denominator(ds: Path) -> int:
    return int(re.search(r"^readonly DENOMINATOR=(\d+)", (ds / "tests/test.sh").read_text(), re.M).group(1))


def ensure_image(ds: Path) -> str:
    """Official verifier image for a Harbor NL2Repo task: built from the task's own tests/Dockerfile
    (pinned upstream digest + canonical tests moved to /nl2repo/canonical + test.sh/evaluator.py)."""
    h = hashlib.sha256(b"".join((ds / "tests" / n).read_bytes()
                                for n in ("Dockerfile", "test.sh", "evaluator.py"))).hexdigest()[:12]
    tag = f"nl2repo-adjscore-{ds.name}:{h}"
    with lock:
        if subprocess.run(["docker", "image", "inspect", tag], capture_output=True).returncode != 0:
            subprocess.run(["docker", "build", "-q", "-t", tag, str(ds / "tests")], check=True,
                           capture_output=True)
    return tag


def row_summary(files: dict, denom: int) -> dict:
    n_file = min(sum(r["file_level"]["passed"] for r in files.values()), denom)
    n_iso = min(sum(r["passed"] for r in files.values()), denom)
    n_fo = sum(len(r.get("full_only", [])) for r in files.values())
    return {"n_passed_file": n_file, "n_passed_isolated": n_iso, "n_full_only": n_fo,
            "n_passed_adjusted": min(sum(r["passed"] for r in files.values()) + n_fo, denom)}


def run_container(image: str, ws: Path, lg: Path, pytest_cmd: str, cpus: int, timeout: int,
                  file_timeout: int, n_files_hint: int = 12) -> subprocess.CompletedProcess:
    me = Path(__file__).resolve()
    cmd = ["timeout", "--signal=KILL", str(timeout + 3 * n_files_hint * file_timeout + 600), "docker", "run",
           "--rm", "--cpus", str(cpus), "--memory", "32g", "-v", f"{ws}:/workspace",
           "-v", f"{lg}:/iso", "-v", f"{me}:/iso_runner.py:ro", "-w", "/workspace",
           "--user", "root", "--entrypoint", "python3", image, "/iso_runner.py", "--inner",
           "/iso/out", "--timeout", str(timeout), "--file-timeout", str(file_timeout),
           "--pytest-cmd", pytest_cmd]
    p = subprocess.run(cmd, capture_output=True)
    subprocess.run(["docker", "run", "--rm", "--entrypoint", "sh", "-v", f"{ws}:/w", "-v", f"{lg}:/v", image,
                    "-c", f"rm -rf /w/* /w/.[!.]* 2>/dev/null; chown -R {os.getuid()}:{os.getgid()} /v; true"],
                   capture_output=True)
    return p


def build_row(res_in: dict, denom: int, off_n: int | None, off_obs, opois, p) -> dict:
    files = res_in.get("files", {})
    rr = res_in.get("official_rerun") or {}
    row = {
        "n_tests": denom,
        "official_n_passed": off_n, "official_observed_tests": off_obs, "official_poisoned": opois,
        "official_rerun_n_passed": min(rr["passed"], denom) if rr else None,
        "official_rerun_poisoned": rr.get("poisoned"), "official_rerun_timeout": bool(rr.get("timeout")),
        "official_rerun_exit": rr.get("exit"),
        # inner finished but nothing collectable (e.g. conftest ImportError): every count is 0, as official
        **({k: None for k in ("n_passed_file", "n_passed_isolated", "n_full_only", "n_passed_adjusted")}
           if res_in.get("n_collected") is None or (res_in["n_collected"] == 0 and (rr.get("passed") or 0) > 0)
           else row_summary(files, denom)),
        "n_collected": res_in.get("n_collected"), "official_has_verdicts": res_in.get("official_has_verdicts"),
        "installed": res_in.get("installed"), "pytest_cmd": res_in.get("pytest_cmd"),
        "files": {k: {"passed_file": v["file_level"]["passed"], "failed_file": v["file_level"]["failed"],
                      "errors_file": v["file_level"]["errors"], "passed_isolated": v["passed"],
                      "n_ids": v["n_ids"], "n_rerun": v["n_rerun"], "recovered": v["recovered"],
                      "still_failing": v.get("still_failing"), "full_only": v.get("full_only", []),
                      "capture_poisoned": v["poisoned"], "still_poisoned": v["still_poisoned"]}
                  | ({"timeout": True} if v.get("timeout") else {})
                  for k, v in files.items()},
        "docker_rc": p.returncode if p is not None else None,
        "method": METHOD, "adjusted_version": ADJ_VERSION,
    }
    if row["n_passed_adjusted"] is not None and off_n is not None:
        row["adjusted_minus_official"] = row["n_passed_adjusted"] - off_n
    if not files and res_in.get("n_collected") == 0 and not (rr.get("passed") or 0):
        row["note"] = "no test collectable by the official command (collection/conftest error): all counts 0"
    elif res_in.get("n_collected") == 0 and (rr.get("passed") or 0) > 0:
        row["error"] = "id collection failed although the official run passed tests"
    elif not files and p is not None:
        row["error"] = (p.stdout + p.stderr).decode("utf-8", "replace")[-2000:]
    return row


def write_json(path: Path, row: dict) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(row, indent=1) + "\n")
    tmp.replace(path)


def score_one(inst: Path, ds: Path, c: dict, denom: int, cpus: int, timeout: int, file_timeout: int) -> None:
    cid = c["checkpoint_id"]
    out = inst / "evaluations_direct" / cid
    off = json.loads((out / "result.json").read_text())
    image = f"nl2repo-direct-verifier-{ds.name}:v01"
    tmp = Path(os.environ.get("TMPDIR", "<DATA>/tmp"))
    ws = Path(tempfile.mkdtemp(prefix="nl2repo-iso.", dir=tmp))
    lg = Path(tempfile.mkdtemp(prefix="nl2repo-iso-log.", dir=tmp))
    try:
        arch = subprocess.run(["git", f"--git-dir={inst}/checkpoints/checkpoint.git", "archive",
                               c["git_commit"]], capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", str(ws)], input=arch, check=True)
        subprocess.run(["chmod", "-R", "a+rwX", str(ws), str(lg)], check=False)
        p = run_container(image, ws, lg, pytest_command(ds), cpus, timeout, file_timeout)
        iso_dir = out / "isolated"
        if iso_dir.exists():
            shutil.rmtree(iso_dir)
        res_in = {}
        if (lg / "out").exists():
            shutil.copytree(lg / "out", iso_dir)
            if (iso_dir / "inner.json").exists():
                res_in = json.loads((iso_dir / "inner.json").read_text())
        otxt = out / "verifier" / "command-01.txt"
        opois = poisoned(otxt.read_text(encoding="utf-8", errors="replace")) if otxt.exists() else None
        row = {"checkpoint_id": cid, "git_commit": c["git_commit"], "git_tree": c.get("git_tree")}
        row |= build_row(res_in, denom, off.get("n_passed"), off.get("observed_tests"), opois, p)
        write_json(out / "result_isolated.json", row)
        log(f"{inst.parent.parent.name}/{cid}: official {row['official_n_passed']} "
            f"(rerun {row['official_rerun_n_passed']}, poisoned={opois}) file {row['n_passed_file']} "
            f"isolated {row['n_passed_isolated']} adjusted {row['n_passed_adjusted']}")
    finally:
        shutil.rmtree(ws, ignore_errors=True)
        shutil.rmtree(lg, ignore_errors=True)


def score_trial(cell: dict, outroot: Path, cpus: int, timeout: int, file_timeout: int) -> None:
    """One Harbor NL2Repo trial (final workspace = <trial>/artifacts/workspace)."""
    trial, ds = Path(cell["trial"]), Path(cell["dataset"])
    out = outroot / cell["job"]
    out.mkdir(parents=True, exist_ok=True)
    denom = denominator(ds)
    diag = json.loads((trial / "verifier/diagnostics.json").read_text())
    tmp = Path(os.environ.get("TMPDIR", "<DATA>/tmp"))
    ws = Path(tempfile.mkdtemp(prefix="nl2repo-adj.", dir=tmp))
    lg = Path(tempfile.mkdtemp(prefix="nl2repo-adj-log.", dir=tmp))
    try:
        image = ensure_image(ds)
        subprocess.run(["cp", "-a", f"{trial}/artifacts/workspace/.", str(ws)], check=True)
        subprocess.run(["chmod", "-R", "a+rwX", str(ws), str(lg)], check=False)
        p = run_container(image, ws, lg, pytest_command(ds), cpus, timeout, file_timeout)
        iso_dir = out / "isolated"
        if iso_dir.exists():
            shutil.rmtree(iso_dir)
        res_in = {}
        if (lg / "out").exists():
            shutil.copytree(lg / "out", iso_dir)
            if (iso_dir / "inner.json").exists():
                res_in = json.loads((iso_dir / "inner.json").read_text())
        cr = [json.loads(l) for l in (trial / "verifier/command-results.jsonl").read_text().splitlines() if l.strip()]
        idx = [r["index"] for r in cr if r.get("pytest")][0]
        ot = trial / "verifier" / f"command-{idx:02d}.txt"
        opois = poisoned(ot.read_text(encoding="utf-8", errors="replace")) if ot.exists() else None
        row = {k: cell.get(k) for k in ("family", "arm", "task", "rep", "job", "reward")}
        row |= {"trial": str(trial), "image": image}
        row |= build_row(res_in, denom, diag.get("credited_passed"), diag.get("observed_tests"), opois, p)
        row["official_reward"] = diag.get("credited_passed", 0) / denom
        if row["n_passed_adjusted"] is not None:
            row["adjusted_reward"] = row["n_passed_adjusted"] / denom
            row["isolated_reward"] = row["n_passed_isolated"] / denom
        write_json(out / "result_isolated.json", row)
        log(f"{cell['job']}: official {row['official_n_passed']} (rerun {row['official_rerun_n_passed']}) "
            f"file {row['n_passed_file']} isolated {row['n_passed_isolated']} adjusted {row['n_passed_adjusted']}"
            f" /{denom}")
    finally:
        subprocess.run(["rm", "-rf", str(ws), str(lg)], check=False)


# ---------------------------------------------------------------- post-hoc adjust of 09-24 rows
def adjust_existing(inst: Path) -> None:
    """Rows written by the 2026-09-24 version lack still_failing/full_only. Recover them from the saved
    logs: the per-test log holds one ``$ pytest ... <id>`` block per re-run id; still failing = re-run
    minus recovered; full-only = still failing and not FAILED/ERROR in the official command-01.txt."""
    ev = inst / "evaluations_direct"
    for d in sorted(p for p in ev.iterdir() if p.is_dir()):
        f = d / "result_isolated.json"
        if not f.exists():
            continue
        r = json.loads(f.read_text())
        if r.get("adjusted_version") or r.get("n_passed_file") is None:
            continue
        src = ev / r["dedup_of"] if r.get("dedup_of") else d
        otxt = (src / "verifier" / "command-01.txt")
        otext = otxt.read_text(encoding="utf-8", errors="replace") if otxt.exists() else ""
        notes = []
        allids = []
        per = {}
        for fn, fr in r["files"].items():
            pt = src / "isolated" / "per_test" / f"{Path(fn).stem}.txt"
            ids = []
            if pt.exists():
                for l in pt.read_text(encoding="utf-8", errors="replace").splitlines():
                    if l.startswith("$ pytest "):
                        ids.append(shlex.split(l[2:])[-1])
            if len(ids) != fr["n_rerun"]:
                notes.append(f"{fn}: parsed {len(ids)} re-run ids != n_rerun {fr['n_rerun']}")
            ftxt = src / "isolated" / "files" / f"{Path(fn).stem}.txt"
            if fr["n_rerun"] == 0 and ftxt.exists() and f"ERROR tests/{fn}" in ftxt.read_text(errors="replace"):
                notes.append(f"{fn}: file-level collection error, ids not re-run (full-only unknown)")
            per[fn] = ids
            allids += ids
        # universe for official verdicts: all re-run ids (a full-only id is by definition one of them)
        off_bad = official_failed(otext, allids)
        n_fo = 0
        for fn, fr in r["files"].items():
            still = [i for i in per[fn] if i not in set(fr["recovered"])]
            fo = [] if off_bad is None else [i for i in still if i not in off_bad]
            fr["still_failing"], fr["full_only"] = still, fo
            n_fo += len(fo)
        r["n_full_only"] = n_fo
        r["n_passed_adjusted"] = min(r["n_passed_isolated"] + n_fo, r["n_tests"])
        if r.get("official_n_passed") is not None:
            r["adjusted_minus_official"] = r["n_passed_adjusted"] - r["official_n_passed"]
        r["official_has_verdicts"] = off_bad is not None
        r["adjusted_version"] = ADJ_VERSION + "-posthoc"
        r["method"] = METHOD
        if notes:
            r["adjust_notes"] = notes
        write_json(f, r)


def summary(instances: list[Path]) -> None:
    """Per cell: official / per-file / adjusted n_passed at the last snapshot <= 1h, 2h, 3h and the
    terminal one (checkpoint ids s01-t<elapsed seconds>-<n>; terminal = non-periodic last row)."""
    print("cell\tn_snap\tn_poisoned\tfirst_poisoned\tmax_full_only\t" + "\t".join(f"{h} off/file/adj" for h in ("1h", "2h", "3h", "final")))
    for inst in instances:
        inst = inst.resolve()
        ev = inst / "evaluations_direct"
        rows = []
        for c in checkpoints(inst):
            p = ev / c["checkpoint_id"] / "result_isolated.json"
            if p.exists():
                rows.append((c, json.loads(p.read_text())))
        if not rows:
            print(f"{inst.parent.parent.name}\t0"); continue
        per = [(c, r) for c, r in rows if re.match(r"s\d+-t\d+-\d+$", c["checkpoint_id"])]
        term = [(c, r) for c, r in rows if c.get("reason") not in ("periodic", "initial", None)]

        def at(sec):
            ok = [(c, r) for c, r in per if int(c["checkpoint_id"].split("-t")[1].split("-")[0]) <= sec + 60]
            return ok[-1][1] if ok else None
        cols = [at(3600), at(7200), at(10800), (term[-1][1] if term else rows[-1][1])]
        fmt = lambda r: "-" if r is None else f"{r['official_n_passed']}/{r['n_passed_file']}/{r.get('n_passed_adjusted', r['n_passed_isolated'])}"
        pois = [c["checkpoint_id"] for c, r in rows if r.get("official_poisoned")]
        mfo = max((r.get("n_full_only") or 0) for _, r in rows)
        print(f"{inst.parent.parent.parent.parent.name}/{inst.parent.parent.name}/{inst.name}\t{len(rows)}\t{len(pois)}\t"
              f"{pois[0] if pois else '-'}\t{mfo}\t" + "\t".join(fmt(r) for r in cols))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("instances", nargs="*", type=Path)
    ap.add_argument("-P", type=int, default=1)
    ap.add_argument("--cpus", type=int, default=8)
    ap.add_argument("--timeout", type=int, default=1200, help="official full-suite rerun (s)")
    ap.add_argument("--file-timeout", type=int, default=300, help="each per-file pytest (s)")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--inner")
    ap.add_argument("--pytest-cmd", default="pytest --continue-on-collection-errors tests")
    ap.add_argument("--trials", type=Path, help="JSON list of Harbor trials {job, trial, dataset, ...}")
    ap.add_argument("--out", type=Path, help="output root for --trials")
    ap.add_argument("--adjust", action="store_true", help="post-hoc adjusted fields for 09-24 rows")
    ap.add_argument("--summary", action="store_true",
                    help="print official vs per-file vs adjusted at 1h/2h/3h/final (no rescoring)")
    ap.add_argument("--recheck-full-only", type=Path,
                    help="print --trials rows with n_full_only recomputed by the adjusted-v2 rule")
    a = ap.parse_args()
    if a.recheck_full_only:
        recheck_full_only(a.recheck_full_only)
        return
    if a.inner:
        inner(a.inner, a.timeout, a.file_timeout, a.pytest_cmd)
        return
    if a.summary:
        summary(a.instances)
        return
    if a.adjust:
        for inst in a.instances:
            adjust_existing(inst.resolve())
        return
    if a.trials:
        cells = json.loads(a.trials.read_text())
        todo = [c for c in cells if a.force or not (a.out / c["job"] / "result_isolated.json").exists()]
        log(f"{len(todo)} trials to rescore (of {len(cells)}), P={a.P}")
        with ThreadPoolExecutor(a.P) as ex:
            futs = [ex.submit(score_trial, c, a.out, a.cpus, a.timeout, a.file_timeout) for c in todo]
            for f in futs:
                try:
                    f.result()
                except Exception as e:
                    log(f"ERROR {e!r}")
        return
    jobs, dedups = [], []
    for inst in a.instances:
        inst = inst.resolve()
        ds = REPO / "datasets" / "nl2repo-codex" / inst.name
        denom = denominator(ds)
        for c in checkpoints(inst):
            out = inst / "evaluations_direct" / c["checkpoint_id"]
            if not (out / "result.json").exists():
                continue
            r = json.loads((out / "result.json").read_text())
            if r.get("dedup_of"):
                dedups.append((out, inst / "evaluations_direct" / r["dedup_of"]))
                continue
            if r.get("pending") or ((out / "result_isolated.json").exists() and not a.force):
                continue
            jobs.append((inst, ds, c, denom))
    log(f"{len(jobs)} snapshots to rescore, {len(dedups)} dedup pointers, P={a.P}")
    with ThreadPoolExecutor(a.P) as ex:
        futs = [ex.submit(score_one, inst, ds, c, denom, a.cpus, a.timeout, a.file_timeout) for inst, ds, c, denom in jobs]
        for f in futs:
            try:
                f.result()
            except Exception as e:  # keep going; report
                log(f"ERROR {e!r}")
    for out, src in dedups:
        s = src / "result_isolated.json"
        if s.exists():
            r = json.loads(s.read_text())
            r["dedup_of"] = src.name
            r["checkpoint_id"] = out.name
            off_n = json.loads((out / "result.json").read_text()).get("n_passed")
            r["official_n_passed"] = off_n
            if r.get("n_passed_adjusted") is not None and off_n is not None:
                r["adjusted_minus_official"] = r["n_passed_adjusted"] - off_n
            write_json(out / "result_isolated.json", r)


if __name__ == "__main__":
    sys.exit(main())
