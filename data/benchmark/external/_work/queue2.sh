#!/bin/bash
cd /home/lpl/momo
while [ ! -f data/benchmark/external/_work/traces/queue.done ]; do sleep 20; done
for c in RC-01 LPL-01; do
  env -u DATABASE_URL nice /home/lpl/.local/share/momo-app/venv/bin/python data/benchmark/external/_work/run_case.py $c > data/benchmark/external/_work/traces/$c.log 2>&1
done
echo ALLDONE > data/benchmark/external/_work/traces/queue2.done
