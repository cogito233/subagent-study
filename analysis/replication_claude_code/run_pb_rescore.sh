#!/usr/bin/env bash
# ProgramBench re-scoring for the tier-B Opus 5.5 cells, reusing the existing scorer
# <DATA>/traj-cov/pb/cy_direct_eval.sh on SHADOW instances (symlinked checkpoint.git, a
# checkpoints.jsonl holding only the terminal checkpoint) so the original cells are never written.
#  (1) jsonschema S/M/H final-workspace on the tests_fixed dataset <DATA>/tmp/jsonschema_fix/k1_fixed/ds
#      (branch 0fcad6a13514 without pytest -x), EVAL_TIMEOUT=7200, par 3, cpus 8 = gen_score_20261012.sh rule.
#  (2) lightningcss Multi s01-final (no final-workspace checkpoint exists) on datasets/programbench-cc283,
#      branch cap 14400, outer 25200 = score_cc_repro_v2_20261003.sh rule.
set -u
W=<DATA>/tmp/cc_repro_tierB_20261110/pb; mkdir -p $W
P=<RUNNER>; B=$P/artifacts/programbench-cc; O=claude-opus-5-5
export TMPDIR=<DATA>/tmp; cd $P
shadow(){ # $1 src instance, $2 shadow dir, $3 checkpoint_id to keep
  mkdir -p $2/checkpoints; ln -sfn $1/checkpoints/checkpoint.git $2/checkpoints/checkpoint.git
  cp $1/run.json $2/; grep "\"checkpoint_id\":\"$3\"" $1/checkpoints/checkpoints.jsonl > $2/checkpoints/checkpoints.jsonl
  echo "shadow of $1 keeping $3 ($(date -Iseconds))" > $2/SHADOW_README; }
JS=stranger6667__jsonschema.d52e881; LC=parcel-bundler__lightningcss.aa2ed1e
for x in "solo cc-repro-ns-r1-20261002 single" "subagent-optional cc-repro-nm-r1-20261002 multi" "subagent-optional cc-repro-haiku-r1-20261002 haiku"; do
  set -- $x; S=$W/js_fixed_$3/$JS; shadow $B/$1/$O/$2/instances/$JS $S s01-final-workspace
  ( DIRECT_STRIDE=1 EVAL_TIMEOUT=7200 bash <DATA>/traj-cov/pb/cy_direct_eval.sh $S <DATA>/tmp/jsonschema_fix/k1_fixed/ds 3 8 > $W/js_fixed_$3.log 2>&1; echo "JSDONE $3" >> $W/js_fixed_$3.log ) &
done
S=$W/lc_multi_final/$LC; shadow $B/subagent-optional/$O/cc-repro-nm-r1-20261002/instances/$LC $S s01-final
( DIRECT_STRIDE=1 EVAL_TIMEOUT=25200 PROGRAMBENCH_BRANCH_TIMEOUT=14400 bash <DATA>/traj-cov/pb/cy_direct_eval.sh $S $P/datasets/programbench-cc283/parcel-bundler--lightningcss.aa2ed1e 3 8 > $W/lc_multi_final.log 2>&1; echo LCDONE >> $W/lc_multi_final.log ) &
wait
echo ALLDONE > $W/DONE
