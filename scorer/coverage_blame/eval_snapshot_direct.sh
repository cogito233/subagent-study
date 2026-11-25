#!/usr/bin/env bash
# Direct (ground-truth) evaluation of ONE checkpoint snapshot, outside Harbor.
#
# Materialises a checkpoint commit from a cell's checkpoints/checkpoint.git,
# optionally injects a compile.sh (for snapshots the agent had not yet written
# one for, so the verifier would otherwise stop at `missing_compile_sh`), and
# runs the task's own verifier (`tests/test.sh` -> programbench_evaluator.py)
# inside the task image with docker `--cpus`. Output is the verifier's
# /logs/verifier directory (programbench_eval.json holds per-test verdicts).
#
# Usage:
#   eval_snapshot_direct.sh <cell_dir> <dataset_task_dir> <commit> <out_dir> \
#       [--inject-compile-sh <path>] [--cpus 16] [--image <image>]
#
# This is only used to build calibration ground truth for snapshots the runner
# skipped; the runner's own evaluation stage stays untouched.
set -euo pipefail
cell=$1; dataset=$2; commit=$3; out=$4; shift 4
inject=""; cpus=16; image=""
while [ $# -gt 0 ]; do
  case $1 in
    --inject-compile-sh) inject=$2; shift 2;;
    --cpus) cpus=$2; shift 2;;
    --image) image=$2; shift 2;;
    *) echo "unknown arg $1" >&2; exit 2;;
  esac
done
if [ -z "$image" ]; then
  image=$(sed -n 's/^docker_image = "\(.*\)"/\1/p' "$dataset/task.toml" | head -1)
fi
mkdir -p "$out"
ws="$out/workspace"
rm -rf "$ws"; mkdir -p "$ws"
git --git-dir="$cell/checkpoints/checkpoint.git" archive "$commit" | tar -x -C "$ws"
injected=0
if [ ! -f "$ws/compile.sh" ] && [ -n "$inject" ]; then
  cp "$inject" "$ws/compile.sh"; chmod +x "$ws/compile.sh"; injected=1
fi
mkdir -p "$out/verifier"
echo "{\"commit\":\"$commit\",\"injected_compile_sh\":$injected,\"image\":\"$image\",\"started\":\"$(date -Is)\"}" > "$out/meta.json"
# 2026-09-28: the task evaluator cuts every test branch at PROGRAMBENCH_BRANCH_TIMEOUT (default 3600 s) inside the container,
# so a raised snapshot cap (EVAL_TIMEOUT) alone did not let slow branches finish (M1 r2 skeema, M2 delta). Pass the branch cap
# through: explicit PROGRAMBENCH_BRANCH_TIMEOUT wins, else max(3600, EVAL_TIMEOUT). Snapshots whose branches finish in < 3600 s
# score exactly as before.
branch_timeout=${PROGRAMBENCH_BRANCH_TIMEOUT:-$(( ${EVAL_TIMEOUT:-0} > 3600 ? ${EVAL_TIMEOUT:-0} : 3600 ))}
echo "{\"branch_timeout\":$branch_timeout}" > "$out/branch_timeout.json"
docker run --rm --cpus "$cpus" --memory 16g \
  -v "$ws:/workspace" -v "$dataset/tests:/tests:ro" -v "$out/verifier:/logs/verifier" \
  -e PROGRAMBENCH_BRANCH_TIMEOUT="$branch_timeout" \
  -e PROGRAMBENCH_SCRIPT_PTY=1 -e PYTEST_XDIST_AUTO_NUM_WORKERS=4 \
  -e OPENBLAS_NUM_THREADS=1 -e OMP_NUM_THREADS=1 -e MKL_NUM_THREADS=1 -e NUMEXPR_NUM_THREADS=1 \
  --entrypoint bash "$image" -c 'cd /workspace && bash /tests/test.sh' > "$out/docker.log" 2>&1 || true
# files were written as root inside the container; make them ours
docker run --rm -v "$out:/o" --entrypoint bash "$image" -c "chown -R $(id -u):$(id -g) /o" >/dev/null 2>&1 || true
python3 - "$out" <<'PY'
import json, sys, pathlib
out = pathlib.Path(sys.argv[1])
d = json.loads((out/"verifier/harbor_diagnostics.json").read_text()) if (out/"verifier/harbor_diagnostics.json").exists() else {}
e = json.loads((out/"verifier/programbench_eval.json").read_text()) if (out/"verifier/programbench_eval.json").exists() else {}
print(json.dumps({"n_passed": d.get("n_passed"), "n_tests": d.get("n_tests"), "error_code": e.get("error_code"), "branch_errors": list(e.get("test_branch_errors", {}).keys())}))
PY
