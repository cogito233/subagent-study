#!/usr/bin/env python3
"""In-container driver: per-test PYTHON line coverage of a ProgramBench workspace
(derived from the Go driver per_test_coverage.py; only steps 1 and 3 differ).

Runs inside the task image (see run_per_test_coverage.sh) with the same layout
the verifier uses: /workspace (agent's final workspace), /tests (task tests +
blobs), plus /covblame (this directory, read-only) and /covblame_out (results).

Pipeline (each step reuses ``programbench_evaluator`` where it has one):

1. ``remove_hashed_files`` (eval_clean_hashes scrub), then run the agent's own
   ``compile.sh`` with a ``go`` shim first on PATH that turns ``go build`` into
   ``go build -cover``. The instrumented ``./executable`` is stashed at
   /opt/covblame/executable_real; ``funcdump.go`` is run on the workspace to
   get the function table of the final code.
2. For every active branch: ``restore_workspace`` + ``extract_trusted_blob``
   (evaluator code), install a wrapper ``executable`` that exec's the real
   binary with ``GOCOVERDIR=$COVBLAME_DIR`` (argv[0] preserved via ``exec -a``
   because curlie derives the HTTP method from its binary name), then run
   ``eval/run.sh`` exactly as ``run_tests_command``/``branch_env`` would, with
   ``PYTEST_PLUGINS=covblame_plugin`` giving each test its own GOCOVERDIR.
   Verdicts are parsed with the evaluator's ``parse_junit``.
3. ``go tool covdata textfmt`` per test directory -> executed blocks ->
   executed functions (block start line inside a funcdump range) and executed
   line ranges.

Output: /covblame_out/per_test_coverage.json
  {"tests": {"<branch>/<junit name>": {"verdict", "funcs": [...],
             "blocks": [[file, start, end], ...], "n_cov_files"}},
   "functions": [funcdump records], "branches": {...timing/notes...}}
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

os.environ.setdefault("PROGRAMBENCH_LOG_DIR", "/covblame_out/logs")
sys.path.insert(0, "/tests")
import programbench_evaluator as ev  # noqa: E402

OUT = Path("/covblame_out")
COV_ROOT = OUT / "cov"
REAL = Path("/opt/covblame/executable_real")
SHIM_DIR = Path("/opt/covblame/bin")
MULTI = os.environ.get("COVBLAME_MULTI", "") == "1"   # trace every workspace .py (src/ packages), not just the entry
WRAPPER = """#!/bin/bash
d="${COVBLAME_DIR:-/covblame_out/cov/_none}"
[ -d "$d" ] || mkdir -p "$d" 2>/dev/null
COVBLAME_DIR="$d" COVBLAME_ENTRY="%s" exec python3 /covblame/%s /opt/covblame/executable_real "$0" "$@"
"""
ENTRY_NAME = ""


def wrapper_text() -> str:
    return WRAPPER % (ENTRY_NAME, "pycov_wrapper_multi.py" if MULTI else "pycov_wrapper.py")


def log(msg: str) -> None:
    print(f"[covblame {time.strftime('%H:%M:%S')}] {msg}", flush=True)


def sh(cmd: str, cwd: Path, timeout: int, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", "-lc", cmd], cwd=cwd, env={**os.environ, **(env or {})},
        capture_output=True, text=True, timeout=timeout,
    )


def install_wrapper() -> None:
    dest = ev.WORKSPACE / "executable"
    if dest.is_dir():
        shutil.rmtree(dest)
    elif dest.exists() or dest.is_symlink():
        dest.unlink()
    dest.write_text(wrapper_text())
    dest.chmod(0o755)


def parse_textfmt(path: Path) -> list[tuple[str, int, int]]:
    blocks = []
    for line in path.read_text().splitlines():
        if line.startswith("mode:") or not line.strip():
            continue
        loc, _nstmt, count = line.rsplit(" ", 2)
        if int(count) <= 0:
            continue
        file, span = loc.split(":", 1)
        start, end = span.split(",")
        blocks.append((file, int(start.split(".")[0]), int(end.split(".")[0])))
    return blocks


def main() -> int:
    ev.bootstrap_toolchain_path()
    metadata = json.loads(ev.METADATA_PATH.read_text())
    workers = os.environ.get("COVBLAME_XDIST_WORKERS", "8")
    OUT.mkdir(parents=True, exist_ok=True)
    COV_ROOT.mkdir(parents=True, exist_ok=True)
    report: dict = {"tests": {}, "functions": [], "branches": {}, "notes": []}

    # --- 1. instrumented build -------------------------------------------------
    removed = ev.remove_hashed_files(ev.WORKSPACE, set(metadata.get("eval_clean_hashes", [])))
    if removed:
        report["notes"].append(f"eval_clean_hashes removed: {removed}")
    compile_sh = ev.WORKSPACE / "compile.sh"
    if not compile_sh.exists():
        report["notes"].append("missing compile.sh")
        (OUT / "per_test_coverage.json").write_text(json.dumps(report, indent=1))
        return 1
    pipr = sh("python3 -m pip install -q coverage 2>&1 | tail -n 2", ev.WORKSPACE, timeout=300)
    report["pip_coverage"] = {"rc": pipr.returncode, "out": (pipr.stdout + pipr.stderr)[-500:]}
    log(f"pip install coverage rc={pipr.returncode}")
    log("running compile.sh (python)")
    comp = sh("chmod +x ./compile.sh && ./compile.sh", ev.WORKSPACE, timeout=900)
    report["compile"] = {"rc": comp.returncode, "stderr_tail": comp.stderr[-4000:]}
    exe = ev.WORKSPACE / "executable"
    if comp.returncode or not exe.exists():
        report["notes"].append("compile failed")
        (OUT / "per_test_coverage.json").write_text(json.dumps(report, indent=1))
        return 1
    REAL.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(exe), REAL)
    REAL.chmod(0o755)
    # which workspace source file is the executable?  (compile.sh installs a script; match by content)
    real_text = REAL.read_bytes()
    src_name = None
    global ENTRY_NAME
    for cand in (ev.WORKSPACE.rglob("*.py") if MULTI else ev.WORKSPACE.glob("*.py")):
        if any(part in ("tests", "eval", "__pycache__") for part in cand.relative_to(ev.WORKSPACE).parts[:-1]):
            continue
        if cand.read_bytes() == real_text:
            src_name = str(cand.relative_to(ev.WORKSPACE))
            break
    report["source_file"] = src_name
    ENTRY_NAME = src_name or "executable"
    report["multi"] = MULTI
    with tempfile.TemporaryDirectory() as td:
        wrap = "pycov_wrapper_multi.py" if MULTI else "pycov_wrapper.py"
        subprocess.run(["bash", "-c", f'COVBLAME_DIR={td} COVBLAME_ENTRY={ENTRY_NAME} exec python3 /covblame/{wrap} {REAL} ./executable --version'],
                       env={**os.environ}, capture_output=True, timeout=60)
        n = len(list(Path(td).glob("*.lines")))
    if n == 0:
        report["notes"].append("wrapper emitted no coverage data")
        (OUT / "per_test_coverage.json").write_text(json.dumps(report, indent=1))
        return 1

    log("python funcdump on final workspace")
    import ast
    functions = []
    cands = sorted(ev.WORKSPACE.rglob("*.py")) if MULTI else sorted(ev.WORKSPACE.glob("*.py"))
    for cand in cands:
        rel = str(cand.relative_to(ev.WORKSPACE))
        if any(part in ("tests", "eval", "__pycache__") for part in cand.relative_to(ev.WORKSPACE).parts[:-1]):
            continue
        try:
            tree = ast.parse(cand.read_text())
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.append({"file": rel, "key": f"{rel}:{node.name}",
                                  "name": node.name, "start": node.lineno, "end": getattr(node, "end_lineno", node.lineno)})
    report["functions"] = functions
    by_file: dict[str, list[dict]] = defaultdict(list)
    for f in functions:
        by_file[f["file"]].append(f)

    ev.remove_oracle_handoff_artifacts()
    install_wrapper()
    with tempfile.TemporaryDirectory(prefix="covblame-snap-") as tmp:
        snap = Path(tmp) / "compiled"
        ev.snapshot_workspace(snap)
        blob_dir = ev.resolve_blob_dir(metadata["instance_id"], metadata)

        # --- 2. run each branch with per-test GOCOVERDIR -----------------------
        for branch, info in metadata["branches"].items():
            if info.get("ignored"):
                continue
            tests = ev.branch_tests(info)
            ignored = {i["name"] for i in info.get("ignored_tests", []) if "name" in i}
            blob = blob_dir / "tests" / f"{branch}.tar.gz"
            started = time.monotonic()
            ev.cleanup_lingering_processes()
            ev.restore_workspace(snap)
            ev.extract_trusted_blob(blob, ev.WORKSPACE)
            install_wrapper()
            run_sh = ev.WORKSPACE / "eval" / "run.sh"
            if not run_sh.exists():
                report["branches"][branch] = {"error": "missing_run_sh"}
                continue
            branch_cov = COV_ROOT / branch
            branch_cov.mkdir(parents=True, exist_ok=True)
            env = ev.branch_env(serial=False, has_rerunfailures=False,
                                extras=metadata.get("branch_env"))
            env.update({
                "PYTEST_XDIST_AUTO_NUM_WORKERS": workers,
                "COVBLAME_ROOT": str(branch_cov),
                "PYTEST_PLUGINS": "covblame_plugin",
                "PYTHONPATH": "/covblame:" + os.environ.get("PYTHONPATH", ""),
            })
            log(f"branch {branch}: {len(tests)} tests")
            serial = bool(metadata.get("force_serial_branches"))
            attempts_left = 2
            best_xml, best_useful, attempts = "", -1, []
            n_expected = len(tests)
            while True:
                sh("rm -f eval/results.xml results.xml", ev.WORKSPACE, timeout=60)
                env = ev.branch_env(serial=serial, has_rerunfailures=False,
                                    extras=metadata.get("branch_env"))
                env.update({
                    "PYTEST_XDIST_AUTO_NUM_WORKERS": "1" if serial else workers,
                    "COVBLAME_ROOT": str(branch_cov),
                    "PYTEST_PLUGINS": "covblame_plugin",
                    "PYTHONPATH": "/covblame:" + os.environ.get("PYTHONPATH", ""),
                })
                if serial:
                    ev.prepare_serial_run_sh(run_sh)
                entry = ev.run_step(ev.run_tests_command(serial=serial), ev.WORKSPACE,
                                    timeout=int(os.environ.get("PROGRAMBENCH_BRANCH_TIMEOUT", "3600")),
                                    env=env, step="run_tests", accept_failure=True)
                ev.cleanup_lingering_processes()
                xml = ev.find_results_xml()
                if xml is None:
                    if best_xml or attempts_left <= 0:
                        break
                    attempts_left -= 1
                    serial = True
                    continue
                raw_xml = xml.read_text(errors="replace")
                crashes, n_t, failures, missing = ev.branch_attempt_metrics(
                    raw_xml, run_output=entry.get("output", ""), expected_tests=n_expected)
                attempts.append({"serial": serial, "crashes": crashes, "n": n_t, "failures": failures,
                                 "missing": missing})
                useful = ev.count_junit_passed(raw_xml)
                if useful > best_useful:
                    best_xml, best_useful = raw_xml, useful
                retry = ev.needs_serial_retry(serial=serial, crashes=crashes, missing=missing,
                                              failures=failures, n_tests=n_t, expected_tests=n_expected,
                                              run_output=entry.get("output", ""))
                deterministic = len(attempts) >= 2 and attempts[-1] == attempts[-2]
                if not retry or attempts_left <= 0 or deterministic:
                    break
                attempts_left -= 1
                serial = True
            xml = best_xml or None
            binfo = {"wall": round(time.monotonic() - started, 1), "rc": entry["returncode"],
                     "n_tests": len(tests), "attempts": attempts}
            if xml is None:
                binfo["error"] = "missing_results_xml"
                binfo["output_tail"] = entry.get("output", "")[-3000:]
                report["branches"][branch] = binfo
                continue
            raw = xml
            parsed, warnings = ev.parse_junit(raw, branch, list(info.get("tests", [])), ignored)
            binfo["crashes"] = ev.count_worker_crashes(raw)
            binfo["warnings"] = warnings
            for t in parsed:
                if t["name"] in ignored or t["name"] not in tests:
                    continue
                report["tests"][f"{branch}/{t['name']}"] = {
                    "verdict": t["status"], "branch": branch, "name": t["name"],
                    "time": t.get("extra", {}).get("time"),
                }
            binfo["passed"] = sum(1 for t in parsed if t["status"] == "passed" and t["name"] in tests)
            report["branches"][branch] = binfo
            log(f"branch {branch}: passed {binfo['passed']}/{len(tests)} in {binfo['wall']}s")

    # --- 3. covdata -> functions ---------------------------------------------
    log("collecting coverage")
    for branch in report["branches"]:
        branch_cov = COV_ROOT / branch
        for name_file in branch_cov.glob("*.name"):
            key = f"{branch}/{name_file.read_text()}"
            d = name_file.with_suffix("")
            rec = report["tests"].get(key)
            if rec is None:
                report["tests"][key] = rec = {"verdict": "missing_from_junit", "branch": branch,
                                              "name": name_file.read_text()}
            cov_files = list(d.glob("*.lines"))
            rec["n_cov_files"] = len(cov_files)
            rec["funcs"] = []
            rec["blocks"] = []
            if not cov_files:
                continue
            per_file: dict = defaultdict(set)
            fname = src_name or "executable"
            for cf in cov_files:
                try:
                    obj = json.loads(cf.read_text())
                except Exception:
                    continue
                if "files" in obj:
                    for fk, ls in obj["files"].items():
                        per_file[fk].update(ls)
                else:
                    per_file[fname].update(obj.get("lines", []))
            funcs = set()
            for fk in sorted(per_file):
                for ln in sorted(per_file[fk]):
                    rec["blocks"].append([fk, ln, ln])
                    for f in by_file.get(fk, []):
                        if f["start"] <= ln <= f["end"]:
                            funcs.add(f["key"])
                            break
            rec["funcs"] = sorted(funcs)
    n = len(report["tests"])
    n_cov = sum(1 for t in report["tests"].values() if t.get("funcs"))
    log(f"{n} tests, {n_cov} with coverage")
    (OUT / "per_test_coverage.json").write_text(json.dumps(report, indent=1))
    return 0


_REL_CACHE: dict[str, str] = {}


def _rel(covpath: str, by_file: dict) -> str:
    """Map a coverage path ('curlie/main.go' = module path + file) to the funcdump
    path (relative to /workspace, e.g. 'src/main.go') by longest suffix match."""
    if covpath in _REL_CACHE:
        return _REL_CACHE[covpath]
    parts = covpath.split("/")
    best = ""
    for cand in by_file:
        cparts = cand.split("/")
        k = 0
        while k < min(len(parts), len(cparts)) and parts[-1 - k] == cparts[-1 - k]:
            k += 1
        if k > 0 and (best == "" or k > _REL_CACHE.get("__k_" + best, 0)):
            best = cand
            _REL_CACHE["__k_" + best] = k
    _REL_CACHE[covpath] = best
    return best


if __name__ == "__main__":
    sys.exit(main())
