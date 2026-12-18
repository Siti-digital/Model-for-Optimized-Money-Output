"""Historical back-test of the current portfolio (CI), each proposed / candidate portfolio and the recommended plan.

Each plan is a household mix of products. Over a window of history it is simulated month by month on the
products' actual monthly total returns (src/backtest/data.py):
  - expense ratios are taken monthly (1/12 of the yearly rate, product by product);
  - the advisory fee (config, yearly rate, monthly) applies to the plans listed in `advisory_applies_to`;
  - transition costs (tax, exit/surrender, spreads, loads of switching from the CI now; src/transition/) are taken
    at the start, so every result is net of them;
  - every 12 months: taxes on the taxable-account share of the portfolio (yearly distributions at the client's own
    rates, by tax class, as in src/location.py's tax drag, plus tax on gains realised by rebalancing, on average
    cost basis) and rebalancing back to the plan's weights;
  - no contributions or withdrawals: this measures the investment decision itself.
Windows: 1, 3, 5, 10 years, trailing (ending at the latest common month) and rolling (every start month of the
common history). Only months inside a window are read; nothing after the window's end is used.
Historical evidence, not a guarantee of future results.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

LABEL = "Historical evidence, not a guarantee of future results."
WINDOW_YEARS = (1, 3, 5, 10)


@dataclass
class BTConfig:
    advisory_fee: float = 0.0  # yearly rate, charged monthly
    advisory_fee_ci: Optional[float] = None  # today's plan's own fee (None: advisory_fee if "CI" is in applies_to)
    advisory_applies_to: Sequence[str] = ("PI", "frontier", "house", "recommended")
    rebalance_months: int = 12
    windows: Sequence[int] = WINDOW_YEARS
    taxes: bool = True
    start_value: Optional[float] = None  # default: the persona's total assets


@dataclass
class PlanInput:
    id: str
    label: str
    type: str  # CI | PI | frontier | house | recommended
    weights: Dict[str, float]
    t0_cost: float = 0.0  # $ paid at the start (transition costs)
    basis_ratio: float = 1.0  # taxable-account cost basis / value at the start (CI: the client's actual ratio)


def simulate(weights: np.ndarray, R: np.ndarray, er: np.ndarray, drag: np.ndarray, adv: float, start: float,
             t0_cost: float, taxable_share: float, basis_ratio: float, qual_rate: float, rebalance: int = 12,
             taxes: bool = True) -> Dict[str, np.ndarray]:
    """One plan over one window. R (months, products) gross monthly returns. Returns wealth path (months+1) and the
    monthly net returns. Costs paid at t0 lower the starting wealth."""
    T = R.shape[0]
    v = (start - t0_cost) * weights
    basis = taxable_share * v.sum() * basis_ratio
    wealth = np.empty(T + 1)
    wealth[0] = start - t0_cost
    monthly_fee = (er + adv) / 12.0
    since_tax = 0
    for m in range(T):
        v = v * (1 + R[m]) * (1 - monthly_fee)
        since_tax += 1
        year_end = (m + 1) % 12 == 0
        last = m == T - 1
        tax = 0.0
        if taxes and taxable_share > 0 and (year_end or last) and since_tax:
            # distributions of the months since the last tax date, in the taxable share (pro rata at the end)
            tax = taxable_share * float(v @ drag) * since_tax / 12.0
            since_tax = 0
        if (m + 1) % rebalance == 0:
            V = v.sum()
            target = V * weights
            turnover = 0.5 * float(np.abs(v - target).sum())
            tv = taxable_share * V
            gain_frac = max(0.0, 1 - basis / tv) if tv > 0 else 0.0
            realised = taxable_share * turnover * gain_frac
            if taxes:
                tax += realised * qual_rate
            basis += realised
            v = target
        if tax:
            v = v * (1 - tax / max(v.sum(), 1e-9))
        wealth[m + 1] = v.sum()
    net = wealth[1:] / np.concatenate([[start - t0_cost], wealth[1:-1]]) - 1 if T else np.array([])
    return {"wealth": wealth, "net": net}


def metrics(wealth: np.ndarray, net: np.ndarray, start: float) -> Dict[str, float]:
    T = len(net)
    end = float(wealth[-1])
    cum = end / start - 1  # net of transition costs (measured from the money before costs)
    ann = (end / start) ** (12 / T) - 1 if T else 0.0
    peak = np.maximum.accumulate(np.concatenate([[start], wealth[1:]]))
    dd = float(np.min(np.concatenate([[start], wealth[1:]]) / peak - 1))
    downside = float(np.sqrt(np.mean(np.minimum(net, 0.0) ** 2)) * np.sqrt(12)) if T else 0.0
    return {"cumulative_return": cum, "annualised_return": ann,
            "volatility": float(np.std(net, ddof=1) * np.sqrt(12)) if T > 1 else 0.0,
            "max_drawdown": dd, "downside_deviation": downside, "ending_wealth": end,
            "net_result": end - start}


def break_even_month(w_plan: np.ndarray, w_ci: np.ndarray) -> Optional[int]:
    """Month (0 = start) from which the plan's wealth stays at least the CI's to the end of the window (a lasting
    recovery of the transition cost, not a first touch that is lost again). None if it is behind at the end."""
    behind = np.nonzero(w_plan < w_ci - 1e-9)[0]
    if len(behind) == 0:
        return 0
    m = int(behind[-1]) + 1
    return m if m < len(w_plan) else None


def run(plans: List[PlanInput], series: Dict[str, Dict[str, float]], months: List[str], er: Dict[str, float],
        drag: Dict[str, float], taxable_share: float, qual_rate: float, start_value: float,
        config: Optional[BTConfig] = None) -> Dict[str, Any]:
    """Back-test every plan over trailing and rolling windows of `months` (the common history)."""
    cfg = config or BTConfig()
    products = sorted({p for pl in plans for p in pl.weights})
    R_all = np.array([[series[p][m] for p in products] for m in months]) if months else np.zeros((0, len(products)))
    erv = np.array([er[p] for p in products])
    dragv = np.array([drag.get(p, 0.0) for p in products])
    W = {pl.id: np.array([pl.weights.get(p, 0.0) for p in products]) for pl in plans}
    ci = next(pl for pl in plans if pl.type == "CI")

    def one(pl: PlanInput, a: int, b: int):
        if pl.type == "CI" and cfg.advisory_fee_ci is not None:
            adv = cfg.advisory_fee_ci
        else:
            adv = cfg.advisory_fee if pl.type in cfg.advisory_applies_to else 0.0
        return simulate(W[pl.id], R_all[a:b], erv, dragv, adv, start_value, pl.t0_cost, taxable_share,
                        pl.basis_ratio, qual_rate, cfg.rebalance_months, cfg.taxes)

    trailing, rolling = [], []
    for yrs in cfg.windows:
        n = 12 * yrs
        if n > len(months):
            for pl in plans:
                trailing.append({"plan_id": pl.id, "window_years": yrs, "kind": "trailing", "available": False,
                                 "note": f"needs {n} months; common history has {len(months)}"})
            continue
        a, b = len(months) - n, len(months)
        sims = {pl.id: one(pl, a, b) for pl in plans}
        for pl in plans:
            m = metrics(sims[pl.id]["wealth"], sims[pl.id]["net"], start_value)
            trailing.append({"plan_id": pl.id, "window_years": yrs, "kind": "trailing", "available": True,
                             "start": months[a], "end": months[b - 1], **m,
                             "break_even_month": break_even_month(sims[pl.id]["wealth"], sims[ci.id]["wealth"]),
                             "vs_ci_ending_wealth": m["ending_wealth"] - float(sims[ci.id]["wealth"][-1])})
        # rolling: every start month with a full window
        starts = range(0, len(months) - n + 1)
        per = {pl.id: [] for pl in plans}
        for s in starts:
            sims = {pl.id: one(pl, s, s + n) for pl in plans}
            ci_end = float(sims[ci.id]["wealth"][-1])
            for pl in plans:
                m = metrics(sims[pl.id]["wealth"], sims[pl.id]["net"], start_value)
                per[pl.id].append((m, ci_end, break_even_month(sims[pl.id]["wealth"], sims[ci.id]["wealth"])))
        for pl in plans:
            rows = per[pl.id]
            ann = np.array([r[0]["annualised_return"] for r in rows])
            dd = np.array([r[0]["max_drawdown"] for r in rows])
            beats = np.array([r[0]["ending_wealth"] > r[1] + 1e-6 for r in rows])
            bes = [r[2] for r in rows if r[2] is not None]
            rolling.append({"plan_id": pl.id, "window_years": yrs, "kind": "rolling", "n_windows": len(rows),
                            "first_start": months[0], "last_start": months[len(months) - n],
                            "annualised_median": float(np.median(ann)), "annualised_worst": float(ann.min()),
                            "annualised_best": float(ann.max()), "max_drawdown_worst": float(dd.min()),
                            "volatility_median": float(np.median([r[0]["volatility"] for r in rows])),
                            "downside_deviation_median": float(np.median([r[0]["downside_deviation"] for r in rows])),
                            "ending_wealth_median": float(np.median([r[0]["ending_wealth"] for r in rows])),
                            "share_beating_ci": float(beats.mean()) if pl.id != ci.id else None,
                            "break_even_month_median": float(np.median(bes)) if bes and pl.id != ci.id else None,
                            "share_breaking_even": (len(bes) / len(rows)) if pl.id != ci.id else None})
    # The whole common period: the full metric set per plan (src/risk_metrics.series_report, vs today's plan as the
    # benchmark) and a block-bootstrap test of the Sharpe-ratio difference recommended vs today (spec 6)
    full: Dict[str, Any] = {}
    if len(months) >= 24:
        import risk_metrics as rm
        from validation import sharpe_difference_test
        sims = {pl.id: one(pl, 0, len(months)) for pl in plans}
        bench = sims[ci.id]["net"]
        rf = float(cfg.risk_free) if getattr(cfg, "risk_free", None) is not None else 0.0
        full["start"], full["end"], full["months"] = months[0], months[-1], len(months)
        full["plans"] = {pl.id: _clean(rm.series_report(sims[pl.id]["net"], 12, rf,
                                                         None if pl.id == ci.id else bench)) for pl in plans}
        if "REC" in sims and "REC" != ci.id:
            full["sharpe_test"] = sharpe_difference_test(sims["REC"]["net"], bench)
    return {"trailing": trailing, "rolling": rolling, "full_period": full}


def _clean(d):
    """JSON-safe: NaN / inf -> None, numpy -> float."""
    if isinstance(d, dict):
        return {k: _clean(v) for k, v in d.items()}
    if isinstance(d, (list, tuple)):
        return [_clean(v) for v in d]
    if d is None or isinstance(d, (bool, str)):
        return d
    try:
        x = float(d)
    except (TypeError, ValueError):
        return d
    return x if np.isfinite(x) else None
