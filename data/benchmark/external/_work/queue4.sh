#!/bin/bash
cd /home/lpl/momo
while [ ! -f data/benchmark/external/_work/traces/queue3.done ]; do sleep 20; done
for cv in "AAII-01 ss70" "AAII-02 ss70" "RC-01 ss70"; do
  set -- $cv
  env -u DATABASE_URL nice /home/lpl/.local/share/momo-app/venv/bin/python data/benchmark/external/_work/run_case.py $1 $2 > data/benchmark/external/_work/traces/$1_$2.log 2>&1
done
echo ALLDONE > data/benchmark/external/_work/traces/queue4.done
