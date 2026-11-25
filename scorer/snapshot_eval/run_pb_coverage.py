#!/usr/bin/env python3
"""Per-test coverage of a ProgramBench cell's FINAL workspace (Go or Python), from a workspace dir.

Runs on the docker host (exechost).  Unlike dsh-lane/scripts/cov_blame/run_per_test_coverage.sh
it takes the final workspace directory directly (Codex native cells have no checkpoint.git).

Usage:
  run_pb_coverage.py --workspace <dir> --dataset <task dir with tests/ and task.toml> --out <dir>
                     --lang go|python [--cpus 16] [--workers 8] [--image IMG]
                     [--multi] [--go-driver-dir <dir with per_test_coverage.py, covblame_plugin.py, funcdump.go>]
                     [--py-driver-dir <dir with per_test_coverage_py.py, pycov_wrapper.py, covblame_plugin.py>]

Result: <out>/per_test_coverage.json  {"tests": {"<branch>/<junit name>": {verdict, funcs, blocks}}, ...}
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--lang", choices=["go", "python"], required=True)
    ap.add_argument("--cpus", default="16")
    ap.add_argument("--workers", default="8")
    ap.add_argument("--image")
    ap.add_argument("--multi", action="store_true", help="python: trace every workspace .py (src/ packages), not only the entry script")
    ap.add_argument("--go-driver-dir", default="<RUNNER>-cov/scripts/cov_blame")
    ap.add_argument("--py-driver-dir", default=os.path.dirname(os.path.abspath(__file__)))
    a = ap.parse_args()
    image = a.image
    if not image:
        m = re.search(r'^docker_image = "(.*)"', open(os.path.join(a.dataset, "task.toml")).read(), re.M)
        image = m.group(1)
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    ws = os.path.join(out, "workspace")
    shutil.rmtree(ws, ignore_errors=True)
    shutil.copytree(a.workspace, ws, symlinks=True, ignore=shutil.ignore_patterns(".git"))
    for d in ("cov", "logs"):
        shutil.rmtree(os.path.join(out, d), ignore_errors=True)
        os.makedirs(os.path.join(out, d))
    driver_dir = a.go_driver_dir if a.lang == "go" else a.py_driver_dir
    driver = "per_test_coverage.py" if a.lang == "go" else "per_test_coverage_py.py"
    json.dump({"image": image, "lang": a.lang, "cpus": a.cpus, "workers": a.workers,
               "workspace_src": os.path.abspath(a.workspace), "started": time.strftime("%FT%T")},
              open(os.path.join(out, "meta.json"), "w"), indent=1)
    t0 = time.time()
    cmd = ["docker", "run", "--rm", "--cpus", a.cpus, "--memory", "16g",
           "-v", f"{ws}:/workspace", "-v", f"{os.path.abspath(a.dataset)}/tests:/tests:ro",
           "-v", f"{os.path.abspath(driver_dir)}:/covblame:ro", "-v", f"{out}:/covblame_out",
           "-e", "PROGRAMBENCH_SCRIPT_PTY=1", "-e", f"COVBLAME_XDIST_WORKERS={a.workers}", "-e", f"COVBLAME_MULTI={1 if a.multi else 0}",
           "--entrypoint", "bash", image, "-c", f"cd /workspace && python3 /covblame/{driver}"]
    with open(os.path.join(out, "driver.log"), "w") as log:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in p.stdout:
            sys.stdout.write(line)
            log.write(line)
        rc = p.wait()
        log.write(f"rc={rc} wall_seconds={int(time.time() - t0)}\n")
    subprocess.run(["docker", "run", "--rm", "-v", f"{out}:/o", "--entrypoint", "bash", image,
                    "-c", f"chown -R {os.getuid()}:{os.getgid()} /o"], capture_output=True)
    print(f"rc={rc} wall_seconds={int(time.time() - t0)}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
