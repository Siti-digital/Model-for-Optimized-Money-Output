#!/bin/bash
cd /home/lpl/momo
for c in AAII-01 AAII-02 TRP-02 TRP-01 KIT-02 PCV-01; do
  env -u DATABASE_URL nice /home/lpl/.local/share/momo-app/venv/bin/python data/benchmark/external/_work/run_case.py $c > data/benchmark/external/_work/traces/$c.log 2>&1
done
echo ALLDONE > data/benchmark/external/_work/traces/queue.done
