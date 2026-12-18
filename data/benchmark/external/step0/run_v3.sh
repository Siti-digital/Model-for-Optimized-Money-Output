#!/bin/bash
# v3: the engine with the step 1 default equity range and the step 7 balance-sheet tie-break, production settings.
cd "$(dirname "$0")/../../../.."
W=data/benchmark/external/_work; out=data/benchmark/external/step0/v3
for c in AAII-01 AAII-02 KIT-01 KIT-02 LPL-01 PCV-01 RC-01 RM-01 RM-02 TRP-01 TRP-02; do
  [ -f $out/traces/${c}_base.json.gz ] && continue
  env -u DATABASE_URL BENCH_WORK=$out BENCH_PATHS=2000 BENCH_FULL=1 .venv/bin/python $W/run_case.py $c > $out/traces/${c}_base.log 2>&1 \
    && echo "v3 $c ok" || echo "v3 $c FAILED"
done
BENCH_WORK=$out BENCH_OUT=$out .venv/bin/python $W/distill.py AAII-01 AAII-02 KIT-01 KIT-02 LPL-01 PCV-01 RC-01 RM-01 RM-02 TRP-01 TRP-02 > $out/distill.log 2>&1
BENCH_WORK=$out BENCH_OUT=$out .venv/bin/python $W/build_outputs.py >> $out/distill.log 2>&1
echo BENCH_DONE
env -u DATABASE_URL .venv/bin/python evaluation/run_evaluation.py --no-llm > evaluation/logs/run_v3.log 2>&1 && echo EVAL_DONE || echo EVAL_FAILED
.venv/bin/python -m pytest -q -p no:warnings tests > evaluation/logs/tests_v3.log 2>&1; tail -2 evaluation/logs/tests_v3.log
echo ALLDONE
