#!/bin/bash
# v6 = v5 + the step 7 minimax-regret tie-break over the firms' forecasts (E15), production settings.
cd "$(dirname "$0")/../../../.."
export MOMO_TIE_BREAK=robust
W=data/benchmark/external/_work; out=data/benchmark/external/step0/v6
cp -r evaluation/results evaluation/results_v5_copy 2>/dev/null
env -u DATABASE_URL .venv/bin/python evaluation/run_evaluation.py --no-llm > evaluation/logs/run_v6.log 2>&1 && .venv/bin/python evaluation/aggregate.py > evaluation/logs/aggregate_v6.log 2>&1 && echo EVAL_DONE || echo EVAL_FAILED
rm -rf evaluation/results_v6; cp -r evaluation/results evaluation/results_v6
for c in AAII-01 AAII-02 KIT-01 KIT-02 LPL-01 PCV-01 RC-01 RM-01 RM-02 TRP-01 TRP-02; do
  [ -f $out/traces/${c}_base.json.gz ] && continue
  env -u DATABASE_URL BENCH_WORK=$out BENCH_PATHS=2000 BENCH_FULL=1 .venv/bin/python $W/run_case.py $c > $out/traces/${c}_base.log 2>&1 \
    && echo "v6 $c ok" || echo "v6 $c FAILED"
done
BENCH_WORK=$out BENCH_OUT=$out .venv/bin/python $W/distill.py AAII-01 AAII-02 KIT-01 KIT-02 LPL-01 PCV-01 RC-01 RM-01 RM-02 TRP-01 TRP-02 > $out/distill.log 2>&1
BENCH_WORK=$out BENCH_OUT=$out .venv/bin/python $W/build_outputs.py >> $out/distill.log 2>&1
echo BENCH_DONE
echo ALLDONE
