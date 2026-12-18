"""CLI: products + persona -> optimizer -> engine -> evaluator -> results/results.json."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from models import load_correlations, load_persona, load_products
from pipeline_trace import build_trace

ROOT = Path(__file__).resolve().parent.parent


def run(products_path: Path, persona_path: Path, out_path: Path, n_paths: int, cma_mode: str = "legacy",
        scenario_model: str = "normal") -> None:
    products = load_products(str(products_path))
    persona = load_persona(str(persona_path))
    trace = build_trace(persona, products, n_paths=n_paths, correlations=load_correlations(str(products_path)),
                        cma_mode=cma_mode, scenario_model=scenario_model)

    h = str(persona.horizon_age)
    cands = {c["id"]: c for c in trace["optimizer"]["candidates"]}
    checks, eng = trace["evaluator"]["checks"], trace["engine"]
    print(f"Persona: {persona.name} | start ${persona.total_value:,.0f} | {n_paths} paths | "
          f"{len(cands)} candidates | after-tax real (today's $)\n")
    print(f"{'rank':>4}  {'candidate':<52} {'switch$':>8} {'vol':>6} {'success':>7} "
          f"{'med@' + h:>10} {'tax(life)':>10}  notes")
    shown = trace["evaluator"]["ranking"][:15] + [trace["recommendation"]["ci_id"]]
    for cid in dict.fromkeys(shown):
        c, e, k = cands[cid], eng[cid], checks[cid]
        print(f"{(k['rank'] or '-'):>4}  {c['label'][:52]:<52} {e['switch']['total']:>8,.0f} {e['volatility']:>6.1%} "
              f"{e['success_probability']:>7.0%} {e['median_at'][h]:>10,.0f} {e['lifetime_tax']:>10,.0f}  "
              f"{'; '.join(k['reasons'])}")
    print("\nRecommendation:")
    for a in trace["recommendation"]["actions"]:
        print(" -", a)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(trace, indent=1, default=float))
    print(f"\nWrote {out_path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--products", default=ROOT / "data/products.json", type=Path)
    ap.add_argument("--persona", default=ROOT / "data/persona.json", type=Path)
    # results/results.json and results.csv are the submission deliverables (scripts/make_results.py)
    ap.add_argument("--out", default=ROOT / "results/trace.json", type=Path)
    ap.add_argument("--paths", default=2000, type=int)
    ap.add_argument("--cma-mode", default="legacy", choices=("legacy", "simple", "advanced"),
                    help="legacy = products.json returns (default); simple/advanced = CMA from data snapshots")
    ap.add_argument("--scenario", default="normal",
                    choices=("normal", "bootstrap", "garch", "heston", "regime", "merton", "t_copula"))
    a = ap.parse_args()
    run(a.products, a.persona, a.out, a.paths, a.cma_mode, a.scenario)
