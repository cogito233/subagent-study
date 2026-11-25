#!/usr/bin/env bash
# Per-test Go function coverage of a finished cell's FINAL workspace.
#
# Usage:
#   run_per_test_coverage.sh <cell_dir> <dataset_task_dir> <out_dir> \
#       [--commit <checkpoint commit, default: last in checkpoints.jsonl>] \
#       [--cpus 16] [--workers 8] [--image <image>]
#
# Materialises the workspace from the cell's checkpoints/checkpoint.git
# (never touches the cell), then runs per_test_coverage.py inside the task
# image with docker --cpus. Result: <out_dir>/per_test_coverage.json
# (per test: verdict of this coverage run + executed functions/blocks) and
# <out_dir>/cov/<branch>/<hash>/ raw GOCOVERDIRs.
set -euo pipefail
cell=$1; dataset=$2; out=$3; shift 3
commit=""; cpus=16; workers=8; image=""
while [ $# -gt 0 ]; do
  case $1 in
    --commit) commit=$2; shift 2;;
    --cpus) cpus=$2; shift 2;;
    --workers) workers=$2; shift 2;;
    --image) image=$2; shift 2;;
    *) echo "unknown arg $1" >&2; exit 2;;
  esac
done
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
if [ -z "$image" ]; then
  image=$(sed -n 's/^docker_image = "\(.*\)"/\1/p' "$dataset/task.toml" | head -1)
fi
if [ -z "$commit" ]; then
  commit=$(tail -1 "$cell/checkpoints/checkpoints.jsonl" | python3 -c 'import json,sys; print(json.load(sys.stdin)["git_commit"])')
fi
mkdir -p "$out"
ws="$out/workspace"; rm -rf "$ws"; mkdir -p "$ws"
git --git-dir="$cell/checkpoints/checkpoint.git" archive "$commit" | tar -x -C "$ws"
rm -rf "$out/cov" "$out/logs"; mkdir -p "$out/cov" "$out/logs"
echo "{\"commit\":\"$commit\",\"image\":\"$image\",\"cpus\":$cpus,\"workers\":$workers,\"started\":\"$(date -Is)\"}" > "$out/meta.json"
start=$(date +%s)
docker run --rm --cpus "$cpus" --memory 16g \
  -v "$ws:/workspace" -v "$dataset/tests:/tests:ro" -v "$here:/covblame:ro" -v "$out:/covblame_out" \
  -e PROGRAMBENCH_SCRIPT_PTY=1 -e COVBLAME_XDIST_WORKERS="$workers" \
  --entrypoint bash "$image" -c 'cd /workspace && python3 /covblame/per_test_coverage.py' 2>&1 | tee "$out/driver.log"
docker run --rm -v "$out:/o" --entrypoint bash "$image" -c "chown -R $(id -u):$(id -g) /o" >/dev/null 2>&1 || true
echo "wall_seconds=$(( $(date +%s) - start ))" | tee -a "$out/driver.log"
