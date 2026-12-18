"""Validation report for every persona (spec section 6) -> results/validation.json, on the full 8-step engine:
convergence, four historical crisis replays, the model vote (the gain under every return model), the
sensitivity tornado, the year-1 hand reconciliation, and the back-test Sharpe-difference test.

    python scripts/run_validation.py [--paths 2000] [--personas reference_couple,...]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import personas as pz  # noqa: E402
import pipeline_trace as pt  # noqa: E402
from cma import load_universe  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--paths", type=int, default=2000)
    ap.add_argument("--personas", default=",".join(p["id"] for p in pz.list_personas()))
    a = ap.parse_args(argv)
    items, ov, mk = load_universe()
    out = {}
    for pid in a.personas.split(","):
        t0 = time.time()
        d, extra = pz.load(pid, {p["id"] for p in items})
        tr = pt.build_trace(pt.persona_from_dict(d), pt.products_from_list(items + extra), n_paths=a.paths,
                            correlations=ov, market=mk)
        bt = tr.get("backtest") or {}
        out[pid] = {"verdict": tr["evaluator"]["verdict"]["verdict"],
                    "recommended": next(c["label"] for c in tr["optimizer"]["candidates"]
                                        if c["id"] == tr["recommendation"]["best_id"]),
                    **(tr.get("validation") or {}),
                    "confirmation": tr["evaluator"].get("confirmation"),
                    "sharpe_difference": (bt.get("full_period") or {}).get("sharpe_test"),
                    "backtest_error": bt.get("error")}
        rec = out[pid].get("reconcile_year1") or {}
        print(f"  {pid}: year-1 reconciliation {'OK' if rec.get('all_match') else 'MISMATCH'}; "
              f"model vote {(out[pid].get('model_vote') or {}).get('share_clearing_hurdle')}; {time.time() - t0:.0f}s",
              flush=True)
    (ROOT / "results" / "validation.json").write_text(json.dumps(out, indent=1, default=float))
    print("results/validation.json written")


if __name__ == "__main__":
    main()
