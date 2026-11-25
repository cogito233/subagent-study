#!/usr/bin/env python3
"""Module-ablation counterfactual for a ProgramBench (Python) workspace: knock out one src module at a
time, re-run the task's own verifier (tests/test.sh in the task image, same as eval_snapshot_direct.sh)
and record what the score drops to.  Runs on the docker host (exechost).

Two ablation modes per module (both are run with --mode both):
  stub    src/<mod>.py is replaced by an AST-derived stub: every top-level function raises
          NotImplementedError when called, every class raises in __init__, every top-level constant is
          None, and a module __getattr__ raises for anything else.  Imports still resolve, so
          `except ImportError` fallbacks in the entry file do NOT trigger -> "any test that executes
          this module fails" (dependency surface).
  delete  src/<mod>.py is removed -> `from src.<mod> import ...` raises ImportError and the entry
          file's own fallback code (if any) takes over -> "marginal value over the main thread's fallback".
  func    (for a monolithic solo workspace) the "module" is the name of a top-level function or class in
          --entry; its body is replaced by `raise NotImplementedError` (mirrors `stub` at function grain).

Usage:
  ablate_modules.py --cell <instance dir> --commit <sha> --dataset <task dir> --out <dir>
                    [--modules a,b,c] [--exclude delta] [--mode stub|delete|both] [--parallel 6]
                    [--cpus 16] [--baseline] [--only-modules-listed]
  ablate_modules.py --workspace <dir> ...      (materialised workspace instead of --cell/--commit)

Layout: <out>/base/workspace (materialised tree), <out>/<mode>/<module>/{workspace (deleted after),
verifier/, docker.log, result.json}, <out>/baseline/… (unablated re-run, sanity), <out>/summary.json.
Each result.json: {module, mode, n_passed, n_tests, error_code, passed: [<branch>/<name>…], wall_s}.
"""
import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

STUB_HEADER = '"""ablated: {mod} (module knocked out for the counterfactual; every use raises)."""\n\n'


def make_stub(src_text: str, mod: str) -> str:
    tree = ast.parse(src_text)
    out = [STUB_HEADER.format(mod=mod)]
    out.append(f"_ABLATED = {mod!r}\n\n")
    out.append("def __getattr__(name):\n    raise NotImplementedError(f'ablated module {_ABLATED}: ' + name)\n\n")
    seen = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in seen:
                continue
            seen.add(node.name)
            out.append(f"def {node.name}(*a, **k):\n    raise NotImplementedError('ablated {mod}.{node.name}')\n\n")
        elif isinstance(node, ast.ClassDef):
            if node.name in seen:
                continue
            seen.add(node.name)
            out.append(f"class {node.name}:\n    def __init__(self, *a, **k):\n        raise NotImplementedError('ablated {mod}.{node.name}')\n\n")
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for t in targets:
                for n in ast.walk(t):
                    if isinstance(n, ast.Name) and n.id not in seen and not n.id.startswith("__"):
                        seen.add(n.id)
                        out.append(f"{n.id} = None\n")
    return "".join(out)


def stub_function(src_text: str, name: str) -> str:
    """Replace the body of top-level def/class `name` in src_text with a raise (keeps signature)."""
    tree = ast.parse(src_text)
    lines = src_text.splitlines(keepends=True)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == name:
            first_body = node.body[0]
            # keep the header lines up to (not including) the first body statement
            head = lines[node.lineno - 1:first_body.lineno - 1]
            if not head:  # one-liner `def f(x):return ...`
                hl = lines[node.lineno - 1]
                colon = hl.index(":")
                head = [hl[:colon + 1] + "\n"]
            if isinstance(node, ast.ClassDef):
                body = f"    def __init__(self, *a, **k):\n        raise NotImplementedError('ablated {name}')\n"
            else:
                body = f"    raise NotImplementedError('ablated {name}')\n"
            return "".join(lines[:node.lineno - 1] + head + [body] + lines[node.end_lineno:])
    raise KeyError(name)


def materialise(cell, commit, dest):
    os.makedirs(dest, exist_ok=True)
    git = ["git", f"--git-dir={os.path.join(cell, 'checkpoints', 'checkpoint.git')}", "archive", commit]
    p1 = subprocess.Popen(git, stdout=subprocess.PIPE)
    subprocess.check_call(["tar", "-x", "-C", dest], stdin=p1.stdout)
    p1.wait()
    if p1.returncode:
        raise SystemExit(f"git archive failed rc={p1.returncode}")


def run_verifier(ws, dataset, image, out, cpus):
    os.makedirs(os.path.join(out, "verifier"), exist_ok=True)
    cmd = ["docker", "run", "--rm", "--cpus", str(cpus), "--memory", "16g",
           "-v", f"{ws}:/workspace", "-v", f"{dataset}/tests:/tests:ro", "-v", f"{out}/verifier:/logs/verifier",
           "-e", "PROGRAMBENCH_SCRIPT_PTY=1", "-e", "PYTEST_XDIST_AUTO_NUM_WORKERS=4",
           "-e", "OPENBLAS_NUM_THREADS=1", "-e", "OMP_NUM_THREADS=1", "-e", "MKL_NUM_THREADS=1", "-e", "NUMEXPR_NUM_THREADS=1",
           "--entrypoint", "bash", image, "-c", "cd /workspace && bash /tests/test.sh"]
    with open(os.path.join(out, "docker.log"), "w") as log:
        rc = subprocess.call(cmd, stdout=log, stderr=subprocess.STDOUT)
    subprocess.call(["docker", "run", "--rm", "-v", f"{out}:/o", "--entrypoint", "bash", image,
                     "-c", f"chown -R {os.getuid()}:{os.getgid()} /o"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return rc


def read_result(out):
    def L(p):
        try:
            return json.load(open(p))
        except Exception:
            return {}
    d = L(os.path.join(out, "verifier", "harbor_diagnostics.json"))
    e = L(os.path.join(out, "verifier", "programbench_eval.json"))
    # test_results lists reruns (pytest-rerunfailures) as duplicate keys; the verifier's n_passed corresponds
    # to the LAST record per key, so take that (first-record would over-count flaky-then-failed tests)
    last = {}
    for t in e.get("test_results", []):
        last[f"{t['branch']}/{t['name']}"] = t.get("status")
    passed = sorted(k for k, st in last.items() if st == "passed")
    return {"n_passed": d.get("n_passed"), "n_tests": d.get("n_tests"), "error_code": e.get("error_code"),
            "branch_errors": sorted(e.get("test_branch_errors", {}).keys()), "passed": passed}


def one(job):
    mode, mod, base, dataset, image, outroot, cpus, entry, entry_patch = job
    out = os.path.join(outroot, mode, mod)
    if os.path.exists(os.path.join(out, "result.json")):
        r = json.load(open(os.path.join(out, "result.json")))
        if r.get("n_passed") is not None and not r.get("error_code"):
            print(f"[skip] {mode}/{mod} already {r['n_passed']}", flush=True)
            return r
    ws = os.path.join(out, "workspace")
    shutil.rmtree(ws, ignore_errors=True)
    shutil.copytree(base, ws, symlinks=True)
    target = os.path.join(ws, "src", f"{mod}.py")
    if mode == "stub":
        stub = make_stub(open(target, encoding="utf-8").read(), mod)
        open(target, "w", encoding="utf-8").write(stub)
        open(os.path.join(out, "stub.py"), "w", encoding="utf-8").write(stub)
    elif mode == "delete":
        os.remove(target)
    elif mode == "func":
        target = os.path.join(ws, entry)
        new = stub_function(open(target, encoding="utf-8").read(), mod)
        open(target, "w", encoding="utf-8").write(new)
        open(os.path.join(out, "stub.py"), "w", encoding="utf-8").write(new)
    elif mode == "baseline":
        pass
    else:
        raise ValueError(mode)
    if entry_patch:
        # literal old->new replacements in the entry file (e.g. fix a broken `except ImportError` fallback
        # so a delete-ablation measures the module, not the entry's bug); every replacement must apply
        ep = os.path.join(ws, entry)
        txt = open(ep, encoding="utf-8").read()
        for rep in entry_patch:
            if rep["old"] not in txt:
                raise RuntimeError(f"entry patch not applicable: {rep['old'][:60]!r}")
            txt = txt.replace(rep["old"], rep["new"])
        open(ep, "w", encoding="utf-8").write(txt)
        shutil.copy(ep, os.path.join(out, "entry_patched.py"))
    shutil.rmtree(os.path.join(ws, "src", "__pycache__"), ignore_errors=True)
    t0 = time.time()
    print(f"[start] {mode}/{mod}", flush=True)
    rc = run_verifier(ws, dataset, image, out, cpus)
    r = read_result(out)
    r.update({"module": mod, "mode": mode, "rc": rc, "wall_s": int(time.time() - t0), "entry": entry})
    json.dump(r, open(os.path.join(out, "result.json"), "w"), indent=1)
    shutil.rmtree(ws, ignore_errors=True)
    print(f"[done] {mode}/{mod} n_passed={r['n_passed']} err={r['error_code']} wall={r['wall_s']}s", flush=True)
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cell")
    ap.add_argument("--commit")
    ap.add_argument("--workspace")
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--modules", default="", help="comma list; src modules (stub/delete) or top-level names in --entry (func)")
    ap.add_argument("--exclude", default="delta", help="comma list of src modules never ablated (entry file)")
    ap.add_argument("--mode", default="both", choices=["stub", "delete", "both", "func"])
    ap.add_argument("--parallel", type=int, default=6)
    ap.add_argument("--cpus", default="16")
    ap.add_argument("--image")
    ap.add_argument("--baseline", action="store_true", help="also re-run the unablated tree")
    ap.add_argument("--entry", default="src/delta.py")
    ap.add_argument("--entry-patch", help="JSON file [{old, new}, ...]: literal replacements applied to --entry in every job")
    a = ap.parse_args()
    entry_patch = json.load(open(a.entry_patch)) if a.entry_patch else None
    dataset = os.path.abspath(a.dataset)
    image = a.image or re.search(r'^docker_image = "(.*)"', open(os.path.join(dataset, "task.toml")).read(), re.M).group(1)
    outroot = os.path.abspath(a.out)
    base = os.path.join(outroot, "base", "workspace")
    if not os.path.exists(os.path.join(base, "compile.sh")):
        shutil.rmtree(base, ignore_errors=True)
        if a.workspace:
            shutil.copytree(a.workspace, base, symlinks=True, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        else:
            materialise(a.cell, a.commit, base)
    excl = set(a.exclude.split(",")) if a.exclude else set()
    if a.mode == "func":
        if not a.modules:
            raise SystemExit("--mode func needs --modules <top-level names in --entry>")
        mods = a.modules.split(",")
    else:
        mods = [m for m in a.modules.split(",") if m] or sorted(
            f[:-3] for f in os.listdir(os.path.join(base, "src")) if f.endswith(".py") and f[:-3] not in excl)
    modes = ["stub", "delete"] if a.mode == "both" else [a.mode]
    jobs = []
    if a.baseline:
        jobs.append(("baseline", "none", base, dataset, image, outroot, a.cpus, a.entry, entry_patch))
    for mode in modes:
        for m in mods:
            jobs.append((mode, m, base, dataset, image, outroot, a.cpus, a.entry, entry_patch))
    json.dump({"cell": a.cell, "commit": a.commit, "workspace": a.workspace, "dataset": dataset, "image": image, "entry_patch": entry_patch,
               "modules": mods, "modes": modes, "parallel": a.parallel, "cpus": a.cpus,
               "started": time.strftime("%FT%T")}, open(os.path.join(outroot, "meta.json"), "w"), indent=1)
    print(f"{len(jobs)} jobs, parallel={a.parallel}", flush=True)
    results = []
    with ThreadPoolExecutor(max_workers=a.parallel) as ex:
        for r in ex.map(one, jobs):
            results.append(r)
    summary = {"jobs": [{k: v for k, v in r.items() if k != "passed"} for r in results]}
    json.dump(summary, open(os.path.join(outroot, "summary.json"), "w"), indent=1)
    for r in results:
        print(f"{r['mode']:8s} {r['module']:22s} {r['n_passed']}")


if __name__ == "__main__":
    main()
