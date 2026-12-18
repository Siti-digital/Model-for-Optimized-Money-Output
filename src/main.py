"""CLI: persona + products (+ CMAs) -> mixes x retirement choices -> engine -> evaluator -> results/results.json."""
from __future__ import annotations

import argparse
import json
from typing import Optional
from pathlib import Path

from cma import apply_cma, load_cma, load_universe
from models import load_persona
from candidates import build_candidates, format_table
from engine import correlation_matrix
from pipeline_trace import build_trace, products_from_list
from risk import apply_risk_profile

ROOT = Path(__file__).resolve().parent.parent


def run(products_path: Path, persona_path: Path, out_path: Path, n_paths: int, method: str = "frontier",
        n_mixes: int = 7, step: float = 0.1, backtest_too: bool = False) -> dict:
    if Path(products_path) == ROOT / "data/products.json":
        items, overrides, market = load_universe()  # products.json + data/universe/*.json
    else:
        pf = json.loads(Path(products_path).read_text())
        items, overrides, market = apply_cma(pf["products"], pf.get("correlation_overrides", []), load_cma())
    products = products_from_list(items)
    persona = load_persona(str(persona_path))
    trace = build_trace(persona, products, n_paths=n_paths, step=step, correlations=overrides,
                        mix_method=method, n_mixes=n_mixes, market=market)

    h = str(persona.horizon_age)
    cands = {c["id"]: c for c in trace["optimizer"]["candidates"]}
    checks, eng = trace["evaluator"]["checks"], trace["engine"]
    prof = trace["inputs"]["risk_profile"]
    print(f"Persona: {persona.name} | profile {prof['name']} | start ${persona.total_value:,.0f} | {n_paths} paths | "
          f"{len(trace['optimizer']['mixes'])} mixes x {trace['optimizer']['n_policies']} choices = {len(cands)} plans\n")
    print(f"{'rank':>4} {'tie':>3}  {'plan':<50} {'vol':>6} {'success':>7} {'p10@' + h:>10} {'med@' + h:>10}  notes")
    shown = trace["evaluator"]["ranking"][:15] + [trace["recommendation"]["ci_id"]]
    for cid in dict.fromkeys(shown):
        c, e, k = cands[cid], eng[cid], checks[cid]
        print(f"{(k['rank'] or '-'):>4} {'=' if k['tied_with_best'] else '':>3}  {c['label'][:50]:<50} "
              f"{e['volatility']:>6.1%} {e['success_probability']:>7.0%} {e['p10_at'][h]:>10,.0f} "
              f"{e['median_at'][h]:>10,.0f}  {'; '.join(k['reasons'])}")
    print("\nObjective:", trace["evaluator"]["objective"])
    print("Recommendation:")
    for a in trace["recommendation"]["actions"]:
        print(" -", a)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(trace, indent=1, default=float))
    print(f"\nWrote {out_path}")
    if backtest_too:
        from backtest.run import backtest, format_table, plans_from_trace, write
        res = backtest(persona, products, {p["id"]: p for p in items}, plans_from_trace(trace))
        print("\n" + format_table(res))
        paths = write(res)
        print(f"Wrote {paths['json']} and {paths['csv']}")
    return trace


def candidates_only(persona_path: Path, out_dir: Path, n_mixes: int = 7, step3: Optional[dict] = None) -> list:
    """Step 3 only: the candidates table (no simulation, no taxes). Writes candidates.json and candidates.csv."""
    import csv
    import time
    t0 = time.perf_counter()
    items, overrides, _ = load_universe()
    products = products_from_list(items)
    persona = load_persona(str(persona_path))
    apply_risk_profile(persona)
    order = list(products)
    corr = correlation_matrix(products, order, overrides)
    rows, info = build_candidates(persona, products, order, corr, n_frontier=n_mixes, step3=step3)
    elapsed = time.perf_counter() - t0
    print(f"Persona: {persona.name} | risk level {info['level']} | band {persona.min_volatility:.1%}-"
          f"{persona.max_volatility:.1%} | {len(rows)} candidates | after fund fees, before tax\n")
    print(format_table(rows, order))
    print(f"\nPolicy: {'; '.join(info['policy']['applied']) or 'off'}")
    print(f"Frontier: {info.get('method')}" + (f" ({info['robust']['n_draws']} draws of mu)" if info.get("robust") else ""))
    tr = info.get("transition") or {}
    if tr.get("surrogate_check"):
        print(f"Transition mixes: cheapest compliant ${list(tr['cheapest_compliant_cost'].values())[0]:,.0f}; "
              f"cost model vs step-5 exact: max error {tr['surrogate_max_rel_error']:.1%}")
    if info.get("stability"):
        st = info["stability"]
        print(f"Stability (mean turnover when inputs move): plain {st['plain']['mean_turnover']:.0%}, "
              f"resampled {st['resampled']['mean_turnover']:.0%} ({st['improvement']:.0%} better)")
    print(f"Runtime: {elapsed:.2f} s")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "candidates.json").write_text(json.dumps(rows, indent=1))
    with (out_dir / "candidates.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "type", "label", "expected_return", "volatility", "weights", "note"])
        for r in rows:
            w.writerow([r["id"], r["type"], r.get("label", ""), r.get("expected_return"), r.get("volatility"),
                        "; ".join(f"{k}={v:.4f}" for k, v in r["weights"].items()),
                        r.get("note", "") + (f" duplicate of {r['duplicate_of']}" if r.get("duplicate_of") else "")])
    print(f"Wrote {out_dir / 'candidates.json'} and candidates.csv")
    return rows


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--products", default=ROOT / "data/products.json", type=Path)
    ap.add_argument("--persona", default=ROOT / "data/persona.json", type=Path)
    ap.add_argument("--out", default=ROOT / "results/results.json", type=Path)
    ap.add_argument("--paths", default=2000, type=int)
    ap.add_argument("--method", default="frontier", choices=["frontier", "grid"])
    ap.add_argument("--mixes", default=7, type=int, help="number of efficient-frontier mixes")
    ap.add_argument("--step", default=0.1, type=float, help="grid method only: allocation step, e.g. 0.1")
    ap.add_argument("--candidates-only", action="store_true", help="step 3 only: print and save the candidates table")
    ap.add_argument("--backtest", action="store_true", help="also back-test CI, candidates and the recommended plan")
    ap.add_argument("--resample", default=None, type=int, help="resampled-frontier draws (0 = plain frontier)")
    ap.add_argument("--stability", action="store_true", help="run the step-3 stability test (about a minute)")
    ap.add_argument("--no-transition", action="store_true", help="skip the transition-aware mixes")
    a = ap.parse_args()
    s3 = {}
    if a.resample is not None:
        s3["resample"] = a.resample
    if a.stability:
        s3["stability"] = True
    if a.no_transition:
        s3["transition_budgets"] = []
    if a.candidates_only:
        candidates_only(a.persona, a.out.parent, a.mixes, s3 or None)
        raise SystemExit(0)
    run(a.products, a.persona, a.out, a.paths, a.method, a.mixes, a.step, a.backtest)
