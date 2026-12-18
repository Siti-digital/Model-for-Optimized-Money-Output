"""Historical back-test of CI vs PI (problem statement 3.1 / 3.2).

Strategies, all on ACTUAL monthly returns of each product's gated proxy (data/snapshots):
  CI (current holdings)   the client's current mix, held at constant weights
  CI (firm mean-variance) what a normal firm would have built at the window start: Markowitz max-Sharpe with
                          the persona's caps, blended with T-bills to the persona's volatility limit, using ONLY
                          data before the window start (no look-ahead). The headline case forms it in 2018 from
                          data up to 2017-12-31.
  PI (proposed)           the proposed mix, paying switching costs (exit/surrender charges, lot-level tax on the
                          taxable account from engine.switching, transaction costs) at the start.

Each is net of fund expense ratios and advisory fees (monthly), with an annual tax drag on the taxable
account's share of income (dividends at the LTCG rate, bond income at the ordinary rate). Windows: 1/3/5/10
years ending at the last common data month, plus the formation-2018 window. Reported: cumulative and annualised
return, volatility, downside deviation, max drawdown, recovery, VaR/CVaR, Sharpe (+ standard error), ending
value, after-tax liquidation value, and the month the PI recovers its transition costs (break-even).

GUARDRAIL: historical results are evidence for a decision, not a guarantee of future performance. Every output
carries the test period, data coverage, assumptions and methodology.
"""
from __future__ import annotations

import json
from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

import risk
import snapshots as snap
from engine import client_rates, sale_tax_rate, switching
from models import Candidate, Persona, Product, persona_options
from optimizer import base_policy
from optimizer_cvar import mean_variance

WINDOWS = (1, 3, 5, 10)
GUARDRAIL = ("Historical results are presented as evidence for the decision, not as a guarantee of future "
             "performance. Past returns of index and ETF proxies differ from any client's actual fund returns.")
METHOD = ("Monthly total returns of each product's market proxy, constant-mix monthly rebalancing, minus "
          "expense ratio and advisory fee each month, minus a tax drag on the taxable account's income. "
          "Transition costs (exit charges, realised-gain tax, transaction costs) are deducted from the PI at "
          "the start. The firm CI is re-formed at each window start from earlier data only.")


def _monthly_history(products: Dict[str, Product], order: List[str], prov: snap.Provenance):
    from scenarios import product_history
    from cma import CMA_MAP, _proxy_for
    cmap = json.loads(CMA_MAP.read_text())["products"]
    accepted = set(snap.gated_tickers())
    hist = product_history(products, order)
    coverage = {}
    for p in order:
        spec = cmap.get(p, {})
        w = _proxy_for(p, products[p], cmap, accepted)
        if w:
            snap.market_returns(list(w), prov)  # record provenance
            s = hist[p].dropna()
            coverage[p] = {"proxy": w, "first": str(s.index[0].date()), "last": str(s.index[-1].date()),
                           "months": len(s), "tier": sorted({snap.manifest().get(t if t.startswith("FRED:") is False
                                                                               else t.split(":")[1], {}).get(
                               "source_tier", "official") for t in (f"YF:{x}" if not x.startswith("FRED:") else x
                                                                    for x in w)})}
        elif spec.get("fixed") or products[p].volatility == 0:
            hist[p] = (1 + products[p].expected_return) ** (1 / 12) - 1
            coverage[p] = {"proxy": "fixed contract rate", "months": None}
        else:
            coverage[p] = {"proxy": None, "excluded": True,
                           "reason": "no gated historical proxy; product cannot be back-tested"}
    return hist.reindex(columns=order), coverage


def _tbill(prov) -> pd.Series:
    return snap.fred_monthly("DGS3MO", prov) / 100 / 12


def _tax_drag(persona: Persona, products: Dict[str, Product], order, w: np.ndarray) -> float:
    """Annual tax on the taxable account's share of income (as a fraction of the whole portfolio)."""
    taxable_share = persona.account_totals()["taxable"] / max(persona.total_value, 1.0)
    rates = client_rates(persona)
    drag = 0.0
    for i, p in enumerate(order):
        pr = products[p]
        if pr.tax_class == "equity":
            drag += w[i] * pr.dividend_yield * (rates["ltcg"] + rates["niit"] + rates["state_ltcg"])
        elif pr.tax_class in ("bond", "ordinary_fund"):
            drag += w[i] * pr.expected_return * (rates["ordinary"] + rates["state"])
    return float(taxable_share * drag)


def _path(r: pd.DataFrame, w: np.ndarray, fee_annual: np.ndarray, adv: float, drag: float) -> pd.Series:
    net = r.values @ w - (fee_annual @ w + adv + drag) / 12
    return pd.Series(net, index=r.index)


def _liquidation_tax(persona, products, order, value_end, basis_taxable, taxable_value_start, w):
    """Tax on unrealised gains if the taxable account were sold at the end (both strategies)."""
    share = taxable_value_start / max(persona.total_value, 1.0)
    taxable_end = value_end * share
    rates = client_rates(persona)
    rate = sum(w[i] * sale_tax_rate(products[p].tax_class, rates) for i, p in enumerate(order)) / max(w.sum(), 1e-9)
    return float(max(0.0, taxable_end - basis_taxable) * rate)


def run_backtest(persona: Persona, products: Dict[str, Product], pi_weights: Dict[str, float],
                 windows: Sequence[int] = WINDOWS, formation_date: str = "2018-01-01",
                 candidate: Optional[Candidate] = None) -> Dict[str, object]:
    """`candidate` (optional) is the engine candidate behind pi_weights, so a keep-holdings (is_ci) PI pays
    nothing and a policy-only change is costed exactly as the engine costs it."""
    prov = snap.Provenance()
    order = list(products)
    hist, coverage = _monthly_history(products, order, prov)
    excluded = [p for p, c in coverage.items() if c.get("excluded")]
    tb = _tbill(prov)
    opts = persona_options(persona)
    adv_ci = float(opts.get("advisory_fee_ci", prov.assumption("default_advisory_fee")))
    adv_pi = float(opts.get("advisory_fee_pi", prov.assumption("default_advisory_fee")))
    tc = float(prov.assumption("transaction_cost"))

    w_ci = np.array([persona.current_weights().get(p, 0.0) for p in order])
    w_pi = np.array([pi_weights.get(p, 0.0) for p in order])
    needed = [p for p in order if (w_ci[order.index(p)] > 0 or w_pi[order.index(p)] > 0)]
    uncovered = [p for p in needed if p in excluded]
    # A product with no history that is held identically in CI and PI does not change the comparison:
    # exclude it from both (disclosed) and back-test the rest, re-weighted.
    same = [p for p in uncovered if abs(w_ci[order.index(p)] - w_pi[order.index(p)]) < 1e-6]
    held_aside = {p: float(w_ci[order.index(p)]) for p in same}
    if same:
        uncovered = [p for p in uncovered if p not in same]
        needed = [p for p in needed if p not in same]
        for w in (w_ci, w_pi):
            for p in same:
                w[order.index(p)] = 0.0
        w_ci = w_ci / max(w_ci.sum(), 1e-12)
        w_pi = w_pi / max(w_pi.sum(), 1e-12)
    fee = np.array([products[p].expense_ratio for p in order])

    # transition cost of the PI, from the engine's own account/lot-level switching model
    cand = candidate or Candidate("PI", dict(pi_weights), base_policy(persona))
    sw = switching(persona, products, cand, order)
    traded = sum(r["sold"] + r["bought"] for r in sw.rows) / 2
    transition = sw.tax + sw.exit + tc * traded
    base_value = persona.total_value * (1 - sum(held_aside.values()))  # the part that is back-tested
    transition_frac = transition / max(base_value, 1.0)
    taxable0 = persona.account_totals()["taxable"]
    basis_ci = sum(h.cost_basis for h in persona.current_portfolio if h.account == "taxable")
    basis_pi = sw.taxable_basis

    data = hist[needed].dropna() if not uncovered else pd.DataFrame()
    out = {"guardrail": GUARDRAIL, "methodology": METHOD, "coverage": coverage, "uncovered_holdings": uncovered,
           "held_aside": {"weights": held_aside, "note": ("No gated history; held identically in CI and PI, so "
                                                          "excluded from both and the rest re-weighted.")
                          if held_aside else None},
           "transition_cost": {"tax": sw.tax, "exit": sw.exit, "transaction": tc * traded, "total": transition,
                               "fraction_of_portfolio": transition_frac},
           "fees": {"advisory_ci": adv_ci, "advisory_pi": adv_pi}, "windows": {}}
    if data.empty:
        out["error"] = f"cannot back-test: no gated history for {uncovered}" if uncovered else "no overlapping data"
        out["provenance"] = prov.to_dict()
        return out
    end = data.index[-1]
    out["data_window"] = [str(data.index[0].date()), str(end.date())]
    r_all = hist.reindex(data.index).fillna(0.0)
    caps = np.array([_cap(persona, products[p]) for p in order])
    open_mask = np.array([products[p].open_to_new_money and p not in excluded for p in order])

    specs = [(f"{n}y", end - pd.DateOffset(years=n) + pd.offsets.MonthEnd(0)) for n in windows]
    specs.append(("since_2018_formation", pd.Timestamp(formation_date) - pd.offsets.MonthEnd(1)))
    for name, start_excl in specs:
        r = r_all[r_all.index > start_excl]
        if len(r) < 6 or start_excl < data.index[0]:
            out["windows"][name] = {"skipped": f"data start {data.index[0].date()} after window start"}
            continue
        prior = hist[hist.index <= start_excl]
        firm = _firm_mv(prior, order, caps & open_mask if caps.dtype == bool else np.where(open_mask, caps, 0.0),
                        tb, persona, start_excl)
        w_firm, cash_firm = firm["w"], firm["cash"]
        cash = tb.reindex(r.index).ffill().fillna(0.0).values
        paths = {
            "CI (current holdings)": _path(r, w_ci, fee, adv_ci, _tax_drag(persona, products, order, w_ci)),
            "CI (firm mean-variance)": _path(r, w_firm, fee, adv_ci, _tax_drag(persona, products, order, w_firm))
            + cash_firm * cash,
            "PI (proposed)": _path(r, w_pi, fee, adv_pi, _tax_drag(persona, products, order, w_pi)),
        }
        start_val = {"CI (current holdings)": 1.0, "CI (firm mean-variance)": 1.0 - _firm_cost(persona, products, order, w_firm, tc),
                     "PI (proposed)": 1.0 - transition_frac}
        res = {}
        values = {}
        for k, s in paths.items():
            v = start_val[k] * np.concatenate([[1.0], np.cumprod(1 + s.values)])
            values[k] = v
            rep = risk.series_report(s.values, 12, rf=float(cash.mean() * 12))
            ending = v[-1] * base_value
            w = w_pi if k.startswith("PI") else (w_ci if "holdings" in k else w_firm)
            basis = basis_pi if k.startswith("PI") else basis_ci
            liq = ending - _liquidation_tax(persona, products, order, ending, basis, taxable0, w)
            res[k] = {**rep, "net_cumulative_after_costs": float(v[-1] - 1), "ending_value": ending,
                      "after_tax_liquidation_value": liq, "start_value_after_costs": start_val[k] * base_value}
        gap = values["PI (proposed)"] - values["CI (current holdings)"]
        ahead = np.nonzero(gap[1:] >= 0)[0]
        months = int(ahead[0] + 1) if len(ahead) and transition_frac > 0 else (0 if transition_frac == 0 and gap[-1] >= 0 else None)
        out["windows"][name] = {
            "test_period": [str(r.index[0].date()), str(r.index[-1].date())], "months": len(r),
            "firm_ci_weights": {p: float(x) for p, x in zip(order, w_firm) if x > 1e-6},
            "firm_ci_cash": float(cash_firm), "firm_ci_formed_with_data_to": str(start_excl.date()),
            "strategies": res,
            "pi_minus_ci": {"ending_value": res["PI (proposed)"]["ending_value"] - res["CI (current holdings)"]["ending_value"],
                            "after_tax_liquidation": res["PI (proposed)"]["after_tax_liquidation_value"]
                            - res["CI (current holdings)"]["after_tax_liquidation_value"]},
            "breakeven_months": months,
            "breakeven_date": str(r.index[months - 1].date()) if months else None,
        }
    out["assumptions_used"] = sorted(prov.assumed)
    out["provenance"] = prov.to_dict()
    return out


def _cap(persona: Persona, p: Product) -> float:
    if p.single_commodity:
        return persona.max_single_commodity_weight
    if p.asset_class == "gold":
        return persona.max_gold_weight
    if p.is_commodity:
        return persona.max_commodity_weight
    return 1.0


def _firm_mv(prior: pd.DataFrame, order, caps, tb, persona, asof) -> Dict[str, object]:
    cols = [p for i, p in enumerate(order) if caps[i] > 0 and p in prior and prior[p].dropna().size >= 36]
    if not cols:
        return {"w": np.zeros(len(order)), "cash": 1.0}
    x = prior[cols].dropna()
    from cma import shrunk_covariance
    cov, _ = shrunk_covariance(x)
    mu = x.mean().values * 12
    rf = float(tb[tb.index <= asof].iloc[-12:].mean() * 12) if len(tb[tb.index <= asof]) else 0.0
    c = np.array([caps[order.index(p)] for p in cols])
    if c.sum() < 1:
        c = c / c.sum()
    mv = mean_variance(mu, cov, c, rf, target_vol=persona.max_volatility)
    w = np.zeros(len(order))
    for p, v in zip(cols, mv["weights"]):
        w[order.index(p)] = v
    return {"w": w, "cash": float(mv["cash_weight"])}


def _firm_cost(persona, products, order, w_firm, tc) -> float:
    sw = switching(persona, products, Candidate("firm", {p: float(x) / max(w_firm.sum(), 1e-9) for p, x in
                                                          zip(order, w_firm) if x > 0}, base_policy(persona)), order)
    traded = sum(r["sold"] + r["bought"] for r in sw.rows) / 2
    return (sw.tax + sw.exit + tc * traded) / max(persona.total_value, 1.0)
