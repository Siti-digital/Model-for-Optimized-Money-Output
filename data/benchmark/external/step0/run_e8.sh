#!/bin/bash
# E8 sweep: time-separable certainty equivalent, wealth at 90 consumed over L years (5 = to 95, 15 = longevity reserve)
cd "$(dirname "$0")/../../../.."
for L in 5 15; do
  export MOMO_CE_FORM=time_separable MOMO_CE_YEARS_AFTER=$L
  env -u DATABASE_URL .venv/bin/python evaluation/run_evaluation.py --no-llm > evaluation/logs/run_e8b_L$L.log 2>&1 \
    && .venv/bin/python evaluation/aggregate.py > /dev/null 2>&1 && rm -rf evaluation/results_e8b_L$L && cp -r evaluation/results evaluation/results_e8b_L$L && echo "E8b L=$L done" || echo "E8b L=$L FAILED"
done
echo ALLDONE
