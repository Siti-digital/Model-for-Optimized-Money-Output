#!/bin/bash
# v5: round 2 fixes (paired bootstrap, lasting break-even, no CI rebalancing tax, retiree gain rates), production settings.
cd "$(dirname "$0")/../../../.."
W=data/benchmark/external/_work; out=data/benchmark/external/step0/v5
echo "tests: run separately"
env -u DATABASE_URL .venv/bin/python evaluation/run_evaluation.py --no-llm > evaluation/logs/run_v5.log 2>&1 && .venv/bin/python evaluation/aggregate.py > evaluation/logs/aggregate_v5.log 2>&1 && echo EVAL_DONE || echo EVAL_FAILED
cp -r evaluation/results evaluation/results_v5
for c in AAII-01 AAII-02 KIT-01 KIT-02 LPL-01 PCV-01 RC-01 RM-01 RM-02 TRP-01 TRP-02; do
  [ -f $out/traces/${c}_base.json.gz ] && continue
  env -u DATABASE_URL BENCH_WORK=$out BENCH_PATHS=2000 BENCH_FULL=1 .venv/bin/python $W/run_case.py $c > $out/traces/${c}_base.log 2>&1 \
    && echo "v3 $c ok" || echo "v3 $c FAILED"
done
BENCH_WORK=$out BENCH_OUT=$out .venv/bin/python $W/distill.py AAII-01 AAII-02 KIT-01 KIT-02 LPL-01 PCV-01 RC-01 RM-01 RM-02 TRP-01 TRP-02 > $out/distill.log 2>&1
BENCH_WORK=$out BENCH_OUT=$out .venv/bin/python $W/build_outputs.py >> $out/distill.log 2>&1
echo BENCH_DONE
echo ALLDONE
# round 3 data: the never-run benchmark v2 cases
env -u DATABASE_URL .venv/bin/python data/benchmark/external_v2/_work/run_v2.py > data/benchmark/external_v2/_work/runs/run.log 2>&1 && echo V2_DONE || echo V2_FAILED
