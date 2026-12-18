import os as _os
from pathlib import Path as _P
REPO = _P(_os.environ.get("BENCH_REPO", _P(__file__).resolve().parents[4]))
WORK = _P(_os.environ.get("BENCH_WORK", REPO / "data/benchmark/external/_work"))  # traces/ and results/
OUTD = _P(_os.environ.get("BENCH_OUT", REPO / "data/benchmark/external"))  # benchmark_comparison.csv
import json, sys, gzip, time
from pathlib import Path
sys.path.insert(0, str(REPO / "src")); sys.path.insert(0, str(_P(__file__).resolve().parent))
import pipeline_trace as pt
from cma import load_universe
from models import persona_from_dict
import personas as P
from engine_cis import CIS
cid = sys.argv[1]
variant = sys.argv[2] if len(sys.argv) > 2 else "base"
raw = json.loads(json.dumps(CIS[cid]))
if variant != "base":
    from engine_cis import VARIANTS
    raw.update(VARIANTS[(cid, variant)])
items, ov, mk = load_universe()
d = P.convert(dict(raw, id=cid))
p = persona_from_dict(d)
# BENCH_EQUITY=playbook: the equity range an advisor would set from the pension playbook's band for the client's age
# (the cases carry no questionnaire, so without this the range is 0-100%)
if _os.environ.get("BENCH_EQUITY") == "playbook":
    from tax import EQUITY_GUIDELINE, guideline
    p.equity_min, p.equity_max = guideline(EQUITY_GUIDELINE, p.age)
N_PATHS = int(_os.environ.get("BENCH_PATHS", "500"))
FULL = _os.environ.get("BENCH_FULL") == "1"  # production step 3 (resampling + stability) instead of the fast setting
prods = pt.products_from_list(items)
t0 = time.time()
tr = pt.build_trace(p, prods, n_paths=N_PATHS, correlations=ov, market=mk, **({} if FULL else {"step3": {"resample": 0, "stability": False}}))
out = (WORK / "traces") / f"{cid}_{variant}.json.gz"
with gzip.open(out, "wt") as f:
    json.dump(tr, f, default=str)
import subprocess
commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout.strip()
dirty = bool(subprocess.run(["git", "status", "--porcelain", "src"], cwd=REPO, capture_output=True, text=True).stdout.strip())
(out.parent / f"{cid}_{variant}.settings.json").write_text(json.dumps({"n_paths": N_PATHS, "full_step3": FULL,
    "equity": (_os.environ.get("BENCH_EQUITY") or "advisor-0-100"), "equity_range": [p.equity_min, p.equity_max],
    "engine_commit": commit + ("-dirty" if dirty else ""), "seconds": round(time.time() - t0)}))
print(cid, variant, "done in", round(time.time()-t0), "s ->", out)
