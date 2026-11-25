#!/usr/bin/env bash
# NL2Repo per-file adjusted score for the tier-B cells, with the SAME script that produced
# <DATA>/nl2repo-cc283/rescore-firstbatch-20261002/ (scripts/nl2repo_isolated_rescore.py,
# md5 db4818ba..., label adjusted-v1-20260925). Output in a new directory; nothing existing is touched.
set -eu
W=<DATA>/tmp/cc_repro_tierB_20261110
cd <RUNNER>; export TMPDIR=<DATA>/tmp
python3 scripts/nl2repo_isolated_rescore.py -P 3 --trials $W/nl2_tierB_cells.json --out $W/nl2_rescore > $W/nl2_rescore.log 2>&1
echo NL2DONE >> $W/nl2_rescore.log
