#!/bin/bash
# v11 = current engine (e7e606b defaults) on benchmark CIs remapped to the actual products (data/benchmark/product_mapping.csv)
cd "$(dirname "$0")/../../../.."
export MOMO_CI_DRIFT=1 MOMO_CMA_ANCHOR=1  # the defaults, stated for the record
P=.venv/bin/python; W=data/benchmark/external/_work; out=data/benchmark/external/step0/v11; mkdir -p $out/traces $out/results
env -u DATABASE_URL $P evaluation/run_evaluation.py --no-llm > evaluation/logs/run_v11.log 2>&1 && $P evaluation/aggregate.py > /dev/null 2>&1 && rm -rf evaluation/results_v11 && cp -r evaluation/results evaluation/results_v11 && echo EVAL_DONE || echo EVAL_FAILED
for c in AAII-01 AAII-02 KIT-01 KIT-02 LPL-01 PCV-01 RC-01 RM-01 RM-02 TRP-01 TRP-02; do
  env -u DATABASE_URL BENCH_WORK=$out BENCH_PATHS=2000 BENCH_FULL=1 $P $W/run_case.py $c > $out/traces/${c}_base.log 2>&1 && echo "v11 $c ok" || echo "v11 $c FAILED"
done
BENCH_WORK=$out BENCH_OUT=$out $P $W/distill.py AAII-01 AAII-02 KIT-01 KIT-02 LPL-01 PCV-01 RC-01 RM-01 RM-02 TRP-01 TRP-02 > /dev/null 2>&1
BENCH_WORK=$out BENCH_OUT=$out $P $W/build_outputs.py > /dev/null 2>&1
echo BENCH_DONE
env -u DATABASE_URL $P data/benchmark/external_v2/_work/run_v2.py --out data/benchmark/external_v2/_work/runs_v11 > /dev/null 2>&1; echo V2_DONE
env -u DATABASE_URL $P data/benchmark/external_v2/_work/run_v2.py --dataset data/benchmark/external_v3 --out data/benchmark/external_v3/_work/runs_v11 > /dev/null 2>&1; echo V3_DONE
env -u DATABASE_URL $P data/benchmark/external_v2/_work/run_v2.py --dataset data/benchmark/external_v4 --out data/benchmark/external_v4/_work/runs_v11 > /dev/null 2>&1; echo V4_DONE
echo ALLDONE
