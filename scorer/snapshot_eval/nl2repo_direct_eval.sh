#!/usr/bin/env bash
# NL2Repo twin of cy_direct_eval.sh: score every distinct snapshot tree of one curve cell with the task's
# official NL2Repo verifier (tests/Dockerfile = pinned upstream evaluation image + evaluator.py/test.sh,
# exactly what score_nl2repo_snapshots_v01.sh builds), writing
#   <instance>/evaluations_direct/<checkpoint_id>/result.json  {n_passed, n_tests, reward, error_code, direct}
# so codex4h_curves.py / normalized_clock.py read NL2Repo cells the same way as ProgramBench ones.
# n_passed = evaluator credited_passed (capped at DENOMINATOR), n_tests = DENOMINATOR.
# Skips: bogus per-step 'initial' seeds, trees already scored, duplicate trees (dedup pointer). A tree with no
# setup.py/pyproject.toml/setup.cfg still runs (pip install -e . fails inside test.sh -> 0 with error_code
# not_installable), so the zero is recorded by the verifier itself, not assumed.
# Usage: nl2repo_direct_eval.sh <instance_dir> <dataset_task_dir> [parallel=4] [cpus=8]
#   EVAL_TIMEOUT (s, default 3600), DIRECT_STRIDE (keep every Nth periodic snapshot; terminals always kept)
set -euo pipefail
inst=$(cd "$1" && pwd); ds=$(cd "$2" && pwd); par=${3:-4}; cpus=${4:-8}   # absolute: docker -v needs host paths
stride=${DIRECT_STRIDE:-1}
export TMPDIR=${TMPDIR:-<DATA>/tmp}; mkdir -p "$TMPDIR"
task=$(basename "$ds")
image="nl2repo-direct-verifier-${task}:v01"
if ! docker image inspect "$image" >/dev/null 2>&1; then
  echo "building $image from $ds/tests" >&2
  docker build -q -t "$image" "$ds/tests" >/dev/null
fi
denom=$(sed -nE 's/^readonly DENOMINATOR=([0-9]+)/\1/p' "$ds/tests/test.sh" | head -1)
test -n "$denom" || { echo "no DENOMINATOR in $ds/tests/test.sh" >&2; exit 2; }
python3 - "$inst" "$stride" <<'PY' > "$inst/.direct_todo"
import json,sys,os
inst=sys.argv[1]; stride=max(1,int(sys.argv[2])); seen={}; first=None; kept=0
for i,l in enumerate(open(os.path.join(inst,"checkpoints/checkpoints.jsonl"))):
    c=json.loads(l); cid=c["checkpoint_id"]; tree=c.get("git_tree")
    if first is None: first=tree
    if i>0 and c.get("reason")=="initial" and tree==first: continue
    if os.path.exists(os.path.join(inst,"evaluations_direct",cid,"result.json")): continue
    if tree in seen: print(f"{cid} {c['git_commit']} dedup {seen[tree]}"); continue
    terminal = c.get("reason") not in ("periodic", "initial", None)
    if stride > 1 and not terminal:
        kept += 1
        if (kept - 1) % stride: continue
    seen[tree]=cid
    print(f"{cid} {c['git_commit']} eval -")
PY
run_one() {
  cid=$1; commit=$2; mode=$3; src=$4
  out="$inst/evaluations_direct/$cid"; mkdir -p "$out"
  if test "$mode" = dedup; then
    echo "{\"checkpoint_id\":\"$cid\",\"dedup_of\":\"$src\",\"pending\":true}" > "$out/result.json"; return
  fi
  ws=$(mktemp -d "$TMPDIR/nl2repo-direct.XXXXXX")
  git --git-dir="$inst/checkpoints/checkpoint.git" archive "$commit" | tar -x -C "$ws"
  chmod -R a+rwX "$ws" 2>/dev/null || true
  mkdir -p "$out/verifier"
  set +e
  timeout --signal=KILL "${EVAL_TIMEOUT:-3600}" docker run --rm --cpus "$cpus" --memory 32g \
    -v "$ws:/workspace" -v "$out/verifier:/logs/verifier" -w /workspace --user root \
    --entrypoint bash "$image" /tests/test.sh > "$out/direct.log" 2>&1
  rc=$?
  set -e
  test $rc -eq 137 && echo "TIMEOUT_OR_ERROR rc=$rc" >> "$out/direct.log"
  docker ps -q --filter "volume=$ws" 2>/dev/null | xargs -r docker rm -f >/dev/null 2>&1 || true
  # test.sh ran as root: files in the scratch workspace and verifier dir are root-owned
  docker run --rm --entrypoint sh -v "$ws:/w" -v "$out/verifier:/v" "$image" -c "rm -rf /w/* /w/.[!.]* 2>/dev/null; chown -R $(id -u):$(id -g) /v; true" >/dev/null 2>&1 || true
  rmdir "$ws" 2>/dev/null || rm -rf "$ws" 2>/dev/null || true
  python3 - "$out" "$cid" "$denom" "$rc" <<'PY'
import json,sys,os
out,cid,denom,rc=sys.argv[1],sys.argv[2],int(sys.argv[3]),int(sys.argv[4])
def L(p):
    try: return json.load(open(p))
    except Exception: return {}
d=L(os.path.join(out,"verifier/diagnostics.json")); rw=L(os.path.join(out,"verifier/reward.json"))
n=d.get("credited_passed", d.get("passed")); ec=None
if n is None:
    ec="verifier_timeout" if rc==137 else "verifier_error"; n=0
else:
    # pip install -e . exit code is command 0 of command-results.jsonl
    try:
        cr=[json.loads(l) for l in open(os.path.join(out,"verifier/command-results.jsonl")) if l.strip()]
        if cr and cr[0].get("exit_code") not in (0,None) and n==0: ec="not_installable"
    except Exception: pass
json.dump({"checkpoint_id":cid,"n_passed":n,"n_tests":denom,"reward":rw.get("reward", n/denom),"error_code":ec,"direct":True,
           "observed_tests":d.get("observed_tests"),"docker_rc":rc},open(os.path.join(out,"result.json"),"w"))
print(cid,n,denom,ec)
PY
}
export -f run_one; export inst ds image cpus denom TMPDIR
{ grep -vE ' eval ' "$inst/.direct_todo" || true; } | while read cid commit mode src; do run_one "$cid" "$commit" "$mode" "$src"; done
grep -E ' eval ' "$inst/.direct_todo" | xargs -P "$par" -L 1 bash -c 'run_one "$0" "$1" "$2" "$3"' || true
# resolve dedup placeholders
python3 - "$inst" <<'PY'
import json,sys,os
inst=sys.argv[1]; d=os.path.join(inst,"evaluations_direct"); n=0
for cid in os.listdir(d):
    p=os.path.join(d,cid,"result.json")
    try: r=json.load(open(p))
    except Exception: continue
    if r.get("pending") and r.get("dedup_of"):
        q=os.path.join(d,r["dedup_of"],"result.json")
        if os.path.exists(q):
            s=json.load(open(q))
            if not s.get("pending"):
                s=dict(s); s["checkpoint_id"]=cid; s["dedup_of"]=r["dedup_of"]; s.pop("pending",None); json.dump(s,open(p,"w")); n+=1
print("resolved dedup:",n)
PY
