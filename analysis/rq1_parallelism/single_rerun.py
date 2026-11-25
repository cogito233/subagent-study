#!/usr/bin/env python3
"""auditfix 11-04 items 2 (jp2a) and 3 (errcheck): re-run lost / hung tests ONE TEST PER PYTEST INVOCATION.
Derived from completion_20261101/scorer/lost_rerun_c.py (the scorer that wrote the lost-test outputs being fixed): same image
(eval dir meta.json), same workspace (git archive of the snapshot commit), same /tests copy with all other branches ignored, same
rerun_filter.py plugin (copied from completion_20261101/scorer, = weaker_r2 copy), same env (scorer_env pty/unset of the instance,
PIP_CONSTRAINT pytest<9.1, PROGRAMBENCH_BRANCH_TIMEOUT=1200, xdist auto 4, BLAS threads 1), same docker limits (--cpus 8 --memory 16g).
The per-test timeout is the task's own (blob eval/run.sh pytest-timeout), untouched. Only change: RERUN_IDS holds one test, and every
test gets its own container (so a hung test cannot take the not-yet-run tests of the same round with it; old ROUNDS=8 could clear only
one hung test per round).
Verdict per test: junit status if present (passed / failure / error / skipped); else TIMEOUT trace (own pytest-timeout fired) -> 'failure'
(hung); else 'not_run'. Read-only on source data; writes only under --out.
Usage: single_rerun.py --jobs jobs.json --out DIR [--par N]
jobs.json: [{"tag", "eval", "inst_dir", "ckpt", "branch", "tests": [...], ...}]; tests of one job run serially."""
import argparse, collections, hashlib, json, os, shutil, subprocess, sys, tempfile, time, datetime
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, "<DATA>/tmp/auditfix_20261104"); from slot import wait_slot
C = "<DATA>/tmp/excl15_20261021/completion_20261101"
DSR = "<RUNNER>/datasets"
FILTER = f"{C}/scorer/rerun_filter.py"
def rundir(inst_dir): return os.path.dirname(os.path.dirname(inst_dir))
def dataset_for(inst_dir):
    f = os.path.join(rundir(inst_dir), "DATASET")
    if os.path.exists(f): return open(f).read().strip()
    for dsn in ("programbench-k1x", "programbench-k1"):
        p = f"{DSR}/{dsn}/{os.path.basename(inst_dir).replace('__', '--')}"
        if os.path.isdir(p): return p
def unset_for(inst_dir):
    for f in (os.path.join(rundir(inst_dir), "UNSET"), f"{C}/scorer_env/" + os.path.basename(inst_dir) + ".unset"):
        if os.path.exists(f): return open(f).read().strip()
    return "0"
def pty_for(inst_dir):
    for f in (os.path.join(rundir(inst_dir), "PTY"), f"{C}/scorer_env/" + os.path.basename(inst_dir) + ".pty",
              f"<DATA>/tmp/excl15_20261021/scorer_env/{os.path.basename(inst_dir)}.pty"):
        if os.path.exists(f): return open(f).read().strip() or "1"
    return "1"
def now(): return datetime.datetime.now().astimezone().isoformat(timespec="seconds")
def run_job(job, OUT, B):
    tag = job["tag"]; res_f = f"{OUT}/{tag}.jsonl"; sum_f = f"{OUT}/{tag}.json"
    if os.path.exists(sum_f): return
    done = {}
    if os.path.exists(res_f):
        for l in open(res_f):
            r = json.loads(l); done[r["test"]] = r
    f, inst_dir, br = job["eval"], job["inst_dir"], job["branch"]
    ds = dataset_for(inst_dir); meta = json.load(open(f"{os.path.dirname(os.path.dirname(f))}/meta.json"))
    image, commit = meta["image"], meta["commit"]
    t_job = time.time()
    for test in job["tests"]:
        if test in done: continue
        work = tempfile.mkdtemp(prefix="af1.", dir=B)
        try:
            ws, lg, td, trd = f"{work}/workspace", f"{work}/verifier", f"{work}/tests", f"{work}/trace"
            os.makedirs(ws); os.makedirs(lg); os.makedirs(trd); os.chmod(trd, 0o777)
            shutil.copytree(f"{ds}/tests", td, symlinks=True)
            m = json.load(open(f"{td}/programbench_task.json"))
            for b, info in m["branches"].items():
                if b != br: info["ignored"] = True
            json.dump(m, open(f"{td}/programbench_task.json", "w"))
            shutil.copy(FILTER, f"{td}/rerun_filter.py")
            open(f"{td}/rerun_ids.txt", "w").write(test + "\n")
            subprocess.run(f"git --git-dir={inst_dir}/checkpoints/checkpoint.git archive {commit} | tar -x -C {ws}", shell=True, check=True)
            name = "af1-" + hashlib.md5((tag + test).encode()).hexdigest()[:12]
            load = os.getloadavg()[0]; nrun = wait_slot()
            t0 = time.time()
            p = subprocess.run(["timeout", "--signal=KILL", "5400", "docker", "run", "--rm", "--name", name, "--cpus", "8", "--memory", "16g",
                "-v", f"{ws}:/workspace", "-v", f"{td}:/tests:ro", "-v", f"{lg}:/logs/verifier", "-v", f"{trd}:/rerun_trace", "-e", "RERUN_TRACE=/rerun_trace/trace.tsv",
                *({"1": ["-v", f"{C}/scorer/zz-unset-color-env.sh:/etc/profile.d/zz-unset-color-env.sh:ro"], "2": ["-v", f"{C}/scorer/zz-unset-color-env-tmuxguard.sh:/etc/profile.d/zz-unset-color-env.sh:ro"]}.get(unset_for(inst_dir), [])),
                "-e", "PROGRAMBENCH_SCRIPT_PTY=" + pty_for(inst_dir), "-e", f"PROGRAMBENCH_BRANCH_TIMEOUT={os.environ.get('BT', '1200')}",
                "-v", "<DATA>/tmp/excl15_20261021/scoring_20261031/pip-constraint.txt:/etc/pip-constraint.txt:ro", "-e", "PIP_CONSTRAINT=/etc/pip-constraint.txt",
                "-e", "PYTEST_XDIST_AUTO_NUM_WORKERS=4", "-e", "OPENBLAS_NUM_THREADS=1", "-e", "OMP_NUM_THREADS=1",
                "-e", "PYTHONPATH=/tests", "-e", "PYTEST_PLUGINS=rerun_filter", "-e", "RERUN_IDS=/tests/rerun_ids.txt",
                "--entrypoint", "bash", image, "-c", "cd /workspace && bash /tests/test.sh"], capture_output=True)
            sec = round(time.time() - t0, 1)
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)
            subprocess.run(["docker", "run", "--rm", "-v", f"{work}:/o", "--entrypoint", "bash", image, "-c", f"chown -R {os.getuid()}:{os.getgid()} /o"], capture_output=True)
            try: e2 = json.load(open(f"{lg}/programbench_eval.json"))
            except Exception: e2 = {}
            st = next((r["status"] for r in e2.get("test_results", []) if r.get("branch") == br and r["name"] == test), None)
            ev = collections.defaultdict(set)
            try:
                for ln in open(f"{trd}/trace.tsv"):
                    e, _, _, key = ln.rstrip("\n").split("\t"); ev[e].add(key)
            except FileNotFoundError: pass
            branch_to = any(s.get("branch") == br and s.get("step") == "run_tests" and "timed out" in (s.get("exception_info") or "") for s in e2.get("log", []))
            hung = test in ev["TIMEOUT"]
            verdict = st if st and st != "not_run" else ("failure" if hung else "not_run")
            msg = next((r.get("message") or "" for r in e2.get("test_results", []) if r.get("branch") == br and r["name"] == test), "")
            row = {"test": test, "verdict": verdict, "junit_status": st, "own_timeout_fired": hung, "started": test in ev["START"],
                   "ended": test in ev["END"], "branch_timeout": branch_to, "eval_error": e2.get("error_code"), "docker_rc": p.returncode,
                   "seconds": sec, "host_load1": round(load, 1), "containers_running_at_start": nrun, "at": now(), "message": str(msg)[:400]}
            open(res_f, "a").write(json.dumps(row) + "\n"); done[test] = row
            print(now(), tag[-70:], test[-60:], verdict, sec, "s", flush=True)
        except Exception as ex:
            print(now(), "FAIL", tag, test, repr(ex)[:300], flush=True)
        finally:
            subprocess.run(["docker", "run", "--rm", "-v", f"{B}:/o", "--entrypoint", "bash", "ubuntu:22.04", "-c", f"rm -rf /o/{os.path.basename(work)}"], capture_output=True)
    c = collections.Counter(r["verdict"] for r in done.values())
    summ = dict(job, image=image, commit=commit, dataset=ds, pty=pty_for(inst_dir), unset=unset_for(inst_dir), verdicts=dict(c),
                passed_now=c.get("passed", 0), still_not_run=c.get("not_run", 0), hung=sorted(t for t, r in done.items() if r["own_timeout_fired"] and r["verdict"] != "passed"),
                statuses={t: r["verdict"] for t, r in done.items()}, seconds=round(time.time() - t_job, 1), finished=now())
    json.dump(summ, open(sum_f, "w"), indent=1)
    print(now(), "JOBDONE", tag, dict(c), flush=True)
if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--jobs", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--par", type=int, default=1); ap.add_argument("--progress-item")
    a = ap.parse_args(); jobs = json.load(open(a.jobs)); OUT = a.out; os.makedirs(OUT, exist_ok=True)
    B = OUT + "_work"; os.makedirs(B, exist_ok=True)
    print("jobs", len(jobs), "tests", sum(len(j["tests"]) for j in jobs), flush=True)
    with ThreadPoolExecutor(a.par) as ex: list(ex.map(lambda j: run_job(j, OUT, B), jobs))
    print("ALLDONE", flush=True)
