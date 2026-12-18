#!/bin/bash
# v8 = v7 + tax gross-up iterated to convergence (unpaid tax no longer dropped): validation study + 11 round-1 cases
cd "$(dirname "$0")/../../../.."
P=.venv/bin/python; W=data/benchmark/external/_work; out=data/benchmark/external/step0/v8; mkdir -p $out/traces $out/results
env -u DATABASE_URL $P evaluation/run_evaluation.py --no-llm > evaluation/logs/run_v8.log 2>&1 && $P evaluation/aggregate.py > /dev/null 2>&1 && rm -rf evaluation/results_v8 && cp -r evaluation/results evaluation/results_v8 && echo EVAL_DONE || echo EVAL_FAILED
for c in AAII-01 AAII-02 KIT-01 KIT-02 LPL-01 PCV-01 RC-01 RM-01 RM-02 TRP-01 TRP-02; do
  env -u DATABASE_URL BENCH_WORK=$out BENCH_PATHS=2000 BENCH_FULL=1 $P $W/run_case.py $c > $out/traces/${c}_base.log 2>&1 && echo "v8 $c ok" || echo "v8 $c FAILED"
done
BENCH_WORK=$out BENCH_OUT=$out $P $W/distill.py AAII-01 AAII-02 KIT-01 KIT-02 LPL-01 PCV-01 RC-01 RM-01 RM-02 TRP-01 TRP-02 > $out/distill.log 2>&1
BENCH_WORK=$out BENCH_OUT=$out $P $W/build_outputs.py >> $out/distill.log 2>&1
echo ALLDONE
