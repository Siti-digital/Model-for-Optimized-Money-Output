#!/bin/bash
# v7 = v5 + E16 (default equity band capped by the volatility limit): the affected (under-50) cases + validation study
cd "$(dirname "$0")/../../../.."
export MOMO_SOLVER_WORKERS=4
P=.venv/bin/python
env -u DATABASE_URL $P data/benchmark/external_v2/_work/run_v2.py --cases MM-013,MM-018,SA-014,SA-018 --out data/benchmark/external_v2/_work/runs_v7 > data/benchmark/external_v2/_work/runs_v7.log 2>&1; grep "^cases" data/benchmark/external_v2/_work/runs_v7.log
env -u DATABASE_URL $P data/benchmark/external_v2/_work/run_v2.py --dataset data/benchmark/external_v3 --cases MM3-009,MM3-012 --out data/benchmark/external_v3/_work/runs_v7 > data/benchmark/external_v3/_work/runs_v7.log 2>&1; grep "^cases" data/benchmark/external_v3/_work/runs_v7.log
out=data/benchmark/external/step0/v7; mkdir -p $out/traces $out/results
for c in PCV-01 RC-01; do env -u DATABASE_URL BENCH_WORK=$out BENCH_PATHS=2000 BENCH_FULL=1 $P data/benchmark/external/_work/run_case.py $c > $out/traces/${c}_base.log 2>&1 && echo "v7 $c ok"; done
BENCH_WORK=$out BENCH_OUT=$out $P data/benchmark/external/_work/distill.py PCV-01 RC-01 2>/dev/null | cut -c1-60
env -u DATABASE_URL $P evaluation/run_evaluation.py --no-llm > evaluation/logs/run_v7.log 2>&1 && $P evaluation/aggregate.py > /dev/null 2>&1 && rm -rf evaluation/results_v7 && cp -r evaluation/results evaluation/results_v7 && echo EVAL_DONE
echo ALLDONE
