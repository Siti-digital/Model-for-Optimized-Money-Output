#!/bin/bash
# Step 0: rerun the v1 benchmark cases at production settings (2,000 paths, full step 3), twice:
#   prod      equity range 0-100% (as v1, which had no questionnaire)
#   playbook  equity range from the pension playbook's band for the client's age
cd "$(dirname "$0")/../../../.."
W=data/benchmark/external/_work
JOBS="AAII-01 AAII-02 KIT-01 KIT-02 LPL-01 PCV-01 RC-01 RM-01 RM-02 TRP-01 TRP-02 RM-01:primary RM-02:ss70 LPL-01:spend LPL-01:retire66 LPL-01:save PCV-01:retire64 AAII-01:ss70 AAII-02:ss70 RC-01:ss70"
for cfg in prod playbook; do for j in $JOBS; do echo "$cfg $j"; done; done | xargs -P 3 -L 1 bash -c '
  cfg=$0; c=${1%%:*}; v=${1#*:}; [ "$v" = "$1" ] && v=base
  out=data/benchmark/external/step0/$cfg
  eq=""; [ "$cfg" = playbook ] && eq=playbook
  env -u DATABASE_URL BENCH_WORK=$out BENCH_PATHS=2000 BENCH_FULL=1 BENCH_EQUITY=$eq \
    .venv/bin/python '"$W"'/run_case.py $c $v > $out/traces/${c}_$v.log 2>&1 && echo "$cfg $c $v ok" || echo "$cfg $c $v FAILED"'
echo ALLDONE
