"""Back-test runner: build the plans (CI, PI, candidates, recommended), their histories and costs, run the windows
and write the results in the fixed schema.

Results schema (results/backtest/backtest.json, results/backtest/backtest_windows.csv):
  JSON {
    "label": str, "generated": ISO date, "persona": str, "start_value": float,
    "test_period": {"first_month", "last_month", "months"},
    "config": {advisory_fee, advisory_applies_to, rebalance_months, windows, taxes},
    "tax": {"taxable_share", "qualified_rate", "ordinary_rate"},
    "plans": [{"id", "label", "type", "weights", "t0_cost", "expense_ratio"}],
    "coverage": [{"product_id", "source", "proxy", "proxy_reason", "first", "last", "proxied_months_in_test",
                  "months_in_test"}],
    "trailing": [{"plan_id", "window_years", "kind": "trailing", "available", "start", "end",
                  "cumulative_return", "annualised_return", "volatility", "max_drawdown", "downside_deviation",
                  "ending_wealth", "net_result", "break_even_month", "vs_ci_ending_wealth"}],
    "rolling":  [{"plan_id", "window_years", "kind": "rolling", "n_windows", "first_start", "last_start",
                  "annualised_median", "annualised_worst", "annualised_best", "max_drawdown_worst",
                  "volatility_median", "downside_deviation_median", "ending_wealth_median",
                  "share_beating_ci", "break_even_month_median", "share_breaking_even"}]
  }
  CSV: one row per (plan, window, kind) with the union of the trailing and rolling columns (CSV_COLUMNS).
"""
from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from backtest.core import LABEL, BTConfig, PlanInput, run
from backtest.data import common_months, product_returns
from engine import client_rates
from location import tax_profile

ROOT = Path(__file__).resolve().parent.parent.parent
OUT = ROOT / "results" / "backtest"
CSV_COLUMNS = ["plan_id", "plan_label", "plan_type", "kind", "window_years", "available", "start", "end",
               "first_start", "last_start", "n_windows", "cumulative_return", "annualised_return", "volatility",
               "max_drawdown", "downside_deviation", "ending_wealth", "net_result", "break_even_month",
               "vs_ci_ending_wealth", "annualised_median", "annualised_worst", "annualised_best",
               "max_drawdown_worst", "volatility_median", "downside_deviation_median", "ending_wealth_median",
               "share_beating_ci", "break_even_month_median", "share_breaking_even"]


def client_tax(persona) -> Dict[str, float]:
    r = client_rates(persona)
    totals = persona.account_totals()
    total = sum(totals.values()) or 1.0
    return {"taxable_share": totals["taxable"] / total, "ordinary_rate": r["ordinary"] + r["state"],
            "qualified_rate": r["ltcg"] + r["niit"] + r["state_ltcg"]}


def drag_at_client_rates(p, rates: Dict[str, float]) -> float:
    """Yearly tax per $ held in a taxable account at the client's rates (same structure as location.tax_profile)."""
    er, dy, tc = max(p.expected_return, 0.0), max(p.dividend_yield, 0.0), p.tax_class
    o, q = rates["ordinary_rate"], rates["qualified_rate"]
    if tc in ("muni", "annuity", "collectible"):
        return 0.0
    if tc in ("bond", "ordinary_fund"):
        return er * o
    if tc == "reit":
        return dy * 0.8 * o
    if tc == "sec1256":
        return er * (0.6 * q + 0.4 * o)
    return dy * q


def transition_cost(persona, products, order, target: Dict[str, float]):
    """Today's cost (tax incl. IRMAA, exit/surrender, spreads, loads) of moving every holding to `target` now, and the
    taxable account's basis / value ratio after the move (kept lots keep their basis; new buys are at value)."""
    from transition.ledger import Plan, Sale, build_spec, excess
    from transition.costs import cannot_move
    hs = persona.current_portfolio
    plans = {i: Plan("switch_now", [Sale(0, excess(persona, h, target, products))]) for i, h in enumerate(hs)
             if not cannot_move(h, products[h.product_id])}
    years = persona.horizon_age - persona.age
    spec, _ = build_spec(persona, products, order, target, plans, years)
    tv = spec.post.get("taxable", 0.0)
    return float(spec.tax_now + spec.exit_now), (spec.taxable_basis / tv if tv > 0 else 1.0)


def backtest(persona, products: Dict[str, Any], raw: Dict[str, Dict[str, Any]], plans: List[Dict[str, Any]],
             config: Optional[BTConfig] = None, series_override: Optional[Dict[str, Dict[str, float]]] = None,
             end_month: Optional[str] = None) -> Dict[str, Any]:
    """plans: [{"id","label","type","weights"}] - the CI must be included (type "CI"). Products: id -> Product;
    raw: id -> product dict (for history sources). end_month ("YYYY-MM"): the test ends there; no later month is
    read (every series is cut at end_month before anything else is computed)."""
    cfg = config or BTConfig()
    order = list(products)
    start = cfg.start_value or persona.total_value
    need = sorted({p for pl in plans for p in pl["weights"]})
    series, prov = {}, {}
    if series_override is not None:
        series = {p: series_override[p] for p in need}
        prov = {p: {"source": "override"} for p in need}
    else:
        non_contract = []
        for p in need:
            s, pv = product_returns(raw[p])
            series[p], prov[p] = s, pv
            if pv["source"] != "contractual rate":
                non_contract.append(p)
        months0 = common_months([series[p] for p in non_contract])
        for p in need:
            if prov[p]["source"] == "contractual rate":
                series[p], _ = product_returns(raw[p], months0)
    if end_month:
        series = {p: {m: v for m, v in s.items() if m <= end_month} for p, s in series.items()}
    missing = [p for p in need if not series[p]]
    if missing:
        raise ValueError(f"No history for {missing}; run scripts/fetch_history.py --products {' '.join(missing)}")
    months = common_months([series[p] for p in need])
    tx = client_tax(persona)
    # Fund prices (Yahoo adjusted close) are already net of the fund's own expense ratio, and a contractual rate is
    # what the holder is credited, so charging the expense ratio again counts it twice (0.03% to 1.5% a year). It is
    # charged only where the history comes from another fund or a blend (a proxy does not carry this product's own
    # costs, e.g. a variable annuity's insurance charges) or from an override series of unknown basis.
    def _net_of_own_fee(pv: Dict[str, Any]) -> bool:
        src = pv.get("source", "")
        return src == "contractual rate" or (src not in ("override", "no history") and not src.startswith("proxy")
                                             and not src.startswith("blend"))
    er = {p: (0.0 if _net_of_own_fee(prov.get(p, {})) else products[p].expense_ratio) for p in need}
    drag = {p: drag_at_client_rates(products[p], tx) for p in need}
    taxable = persona.account_totals()["taxable"]
    tb = sum(h.cost_basis for h in persona.current_portfolio if h.account == "taxable")
    pin = []
    for pl in plans:
        is_ci = pl["type"] == "CI"
        if is_ci:
            cost, ratio = 0.0, (tb / taxable if taxable > 0 else 1.0)
        else:
            cost, ratio = transition_cost(persona, products, order, pl["weights"])
        pin.append(PlanInput(pl["id"], pl.get("label", pl["id"]), pl["type"], dict(pl["weights"]), cost, ratio))
    res = run(pin, series, months, er, drag, tx["taxable_share"], tx["qualified_rate"], start, cfg)
    coverage = []
    for p in need:
        pv = prov[p]
        proxied = sum(1 for m in months if pv.get("proxy_until") and m <= pv["proxy_until"])
        coverage.append({"product_id": p, "source": pv.get("source"), "proxy": pv.get("proxy"),
                         "proxy_reason": pv.get("proxy_reason") or pv.get("reason"), "first": pv.get("first"),
                         "last": pv.get("last"), "proxied_months_in_test": proxied, "months_in_test": len(months)})
    return {
        "label": LABEL, "generated": date.today().isoformat(), "persona": persona.name, "start_value": start,
        "test_period": {"first_month": months[0] if months else None, "last_month": months[-1] if months else None,
                        "months": len(months)},
        "config": {"advisory_fee": cfg.advisory_fee, "advisory_applies_to": list(cfg.advisory_applies_to),
                   "rebalance_months": cfg.rebalance_months, "windows": list(cfg.windows), "taxes": cfg.taxes},
        "tax": tx,
        "plans": [{"id": p.id, "label": p.label, "type": p.type, "weights": p.weights, "t0_cost": p.t0_cost,
                   "expense_ratio": sum(w * products[k].expense_ratio for k, w in p.weights.items()),
                   "fee_charged_on_history": sum(w * er[k] for k, w in p.weights.items())} for p in pin],
        "fee_basis": "fund histories are net of each fund's own expense ratio; the ratio is charged again only on "
                     "proxy or blended histories, plus the advisory fee on every plan it applies to",
        "coverage": coverage,
        **res,
    }


def plans_from_trace(trace: Dict[str, Any]) -> List[Dict[str, Any]]:
    """CI, the proposed portfolio (if any), every candidate mix and the recommended plan's mix."""
    out = []
    for r in trace["optimizer"].get("candidates_table", []):
        if r.get("skipped"):
            continue
        out.append({"id": r["id"], "label": r.get("label", r["id"]), "type": r["type"], "weights": r["weights"]})
    best = trace["recommendation"]["best_id"]
    c = next(x for x in trace["optimizer"]["candidates"] if x["id"] == best)
    w = trace["inputs"]["current_weights"] if c["is_ci"] else c["weights"]
    out.append({"id": "REC", "label": "Recommended: " + c["label"], "type": "recommended" if not c["is_ci"] else "CI",
                "weights": w})
    if not any(p["type"] == "CI" for p in out):
        out.insert(0, {"id": "CI", "label": "Current portfolio", "type": "CI", "weights": trace["inputs"]["current_weights"]})
    if out[-1]["type"] == "CI":  # recommendation is to keep the CI: no separate row
        out.pop()
    return out


def write(results: Dict[str, Any], out_dir: Path = OUT) -> Dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jp, cp = out_dir / "backtest.json", out_dir / "backtest_windows.csv"
    jp.write_text(json.dumps(results, indent=1))
    labels = {p["id"]: (p["label"], p["type"]) for p in results["plans"]}
    with cp.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        w.writeheader()
        for row in results["trailing"] + results["rolling"]:
            w.writerow({**row, "plan_label": labels[row["plan_id"]][0], "plan_type": labels[row["plan_id"]][1]})
    return {"json": jp, "csv": cp}


def format_table(results: Dict[str, Any]) -> str:
    labels = {p["id"]: p for p in results["plans"]}
    tp = results["test_period"]
    lines = [f"{results['label']}  Test period {tp['first_month']} to {tp['last_month']} ({tp['months']} months); "
             f"start ${results['start_value']:,.0f}; advisory fee {results['config']['advisory_fee']:.2%}.", ""]
    lines.append(f"{'plan':<5} {'type':<11} {'win':>4} {'trailing ann.':>13} {'vol':>6} {'max DD':>7} {'down':>6} "
                 f"{'ending $':>11} {'vs CI':>10} {'BE mo':>5} | {'rolling med':>11} {'worst':>7} {'beats CI':>8}")
    roll = {(r["plan_id"], r["window_years"]): r for r in results["rolling"]}
    for t in results["trailing"]:
        if not t.get("available"):
            continue
        r = roll.get((t["plan_id"], t["window_years"]), {})
        p = labels[t["plan_id"]]
        beats = r.get("share_beating_ci")
        lines.append(f"{t['plan_id']:<5} {p['type']:<11} {t['window_years']:>3}y {t['annualised_return']:>13.2%} "
                     f"{t['volatility']:>6.1%} {t['max_drawdown']:>7.1%} {t['downside_deviation']:>6.1%} "
                     f"{t['ending_wealth']:>11,.0f} {t['vs_ci_ending_wealth']:>10,.0f} "
                     f"{str(t['break_even_month']) if t['break_even_month'] is not None else '-':>5} | "
                     f"{r.get('annualised_median', 0):>11.2%} {r.get('annualised_worst', 0):>7.2%} "
                     f"{(f'{beats:.0%}' if beats is not None else '-'):>8}")
    lines.append("")
    lines.append("Coverage: " + "; ".join(
        f"{c['product_id']}={c['source']}" + (f" (proxy {c['proxy']} for {c['proxied_months_in_test']} months)"
                                               if c.get("proxy") and c["proxied_months_in_test"] else "")
        for c in results["coverage"]))
    return "\n".join(lines)
