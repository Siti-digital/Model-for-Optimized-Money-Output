"""Risk metrics (spec section 2). Pure functions on numpy arrays.

Return-series metrics take simple returns `r` (1-D, or 2-D (paths, periods) pooled where noted) and
`periods` per year (12 monthly, 1 annual). Wealth-path metrics take value paths V (paths, T+1).
Goal metrics take an engine result (EngineResult.extra from engine.evaluate).
"""
from __future__ import annotations

from typing import Dict, Optional

import numpy as np
from scipy import stats

Z05 = stats.norm.ppf(0.05)  # -1.645


# ------------------------------------------------------------------ bumpiness

def volatility(r, periods: int = 1) -> float:
    r = np.asarray(r, float).ravel()
    return float(np.std(r, ddof=1) * np.sqrt(periods))


def downside_deviation(r, mar: float = 0.0, periods: int = 1) -> float:
    """sigma_D = sqrt(mean(min(r - MAR, 0)^2)); MAR per period."""
    r = np.asarray(r, float).ravel()
    return float(np.sqrt(np.mean(np.minimum(r - mar, 0.0) ** 2)) * np.sqrt(periods))


def beta(r, rm) -> float:
    r, rm = np.asarray(r, float), np.asarray(rm, float)
    return float(np.cov(r, rm, ddof=1)[0, 1] / np.var(rm, ddof=1))


# ------------------------------------------------------------------ tail

def drawdowns(values) -> np.ndarray:
    v = np.asarray(values, float)
    peak = np.maximum.accumulate(v, axis=-1)
    return v / np.where(peak > 0, peak, np.nan) - 1.0


def max_drawdown(values) -> np.ndarray | float:
    """MDD = min_t (V_t / max_{s<=t} V_s - 1). Per path if 2-D."""
    d = np.nan_to_num(drawdowns(values), nan=-1.0)
    out = d.min(axis=-1)
    return float(out) if np.ndim(out) == 0 else out


def recovery_time(values) -> Optional[int]:
    """Periods from the deepest trough back to the prior peak (None if never recovered). 1-D path."""
    v = np.asarray(values, float)
    d = drawdowns(v)
    if not np.isfinite(d).any() or np.nanmin(d) >= 0:
        return 0
    trough = int(np.nanargmin(d))
    peak_val = np.maximum.accumulate(v)[trough]
    after = np.nonzero(v[trough:] >= peak_val)[0]
    return int(after[0]) if len(after) else None


def ulcer_index(values) -> float:
    d = np.nan_to_num(drawdowns(values), nan=-1.0)
    return float(np.sqrt(np.mean(d ** 2)))


def var_parametric(r, alpha: float = 0.05) -> float:
    r = np.asarray(r, float).ravel()
    return float(-(r.mean() + stats.norm.ppf(alpha) * r.std(ddof=1)))


def var_cornish_fisher(r, alpha: float = 0.05) -> float:
    r = np.asarray(r, float).ravel()
    z = stats.norm.ppf(alpha)
    s, k = stats.skew(r), stats.kurtosis(r)  # k = excess kurtosis
    zcf = z + (z ** 2 - 1) * s / 6 + (z ** 3 - 3 * z) * k / 24 - (2 * z ** 3 - 5 * z) * s ** 2 / 36
    return float(-(r.mean() + zcf * r.std(ddof=1)))


def var_historical(r, alpha: float = 0.05) -> float:
    return float(-np.quantile(np.asarray(r, float).ravel(), alpha))


def cvar(r, alpha: float = 0.05) -> float:
    """Expected shortfall: -E[r | r <= alpha-quantile]."""
    r = np.asarray(r, float).ravel()
    q = np.quantile(r, alpha)
    return float(-r[r <= q].mean())


# ------------------------------------------------------------------ relative

def tracking_error(r, rb, periods: int = 1) -> float:
    return volatility(np.asarray(r) - np.asarray(rb), periods)


def tracking_difference(r, rb, periods: int = 1) -> float:
    return float((np.mean(r) - np.mean(rb)) * periods)


def information_ratio(r, rb, periods: int = 1) -> float:
    te = tracking_error(r, rb, periods)
    return float(tracking_difference(r, rb, periods) / te) if te > 0 else float("nan")


def capture(r, rb) -> Dict[str, float]:
    r, rb = np.asarray(r, float), np.asarray(rb, float)
    up, dn = rb > 0, rb < 0
    return {"up": float(r[up].mean() / rb[up].mean()) if up.any() else float("nan"),
            "down": float(r[dn].mean() / rb[dn].mean()) if dn.any() else float("nan")}


# ------------------------------------------------------------------ reward per risk

def cagr(values, periods: int = 1) -> float:
    v = np.asarray(values, float)
    n = (len(v) - 1) / periods
    return float((v[-1] / v[0]) ** (1 / n) - 1) if v[0] > 0 and v[-1] > 0 and n > 0 else float("nan")


def sharpe(r, rf: float = 0.0, periods: int = 1) -> Dict[str, float]:
    """Annualised Sharpe and its standard error sqrt((1 + SR^2/2) / T_years) (Lo 2002, spec 2)."""
    r = np.asarray(r, float).ravel()
    ex = r - rf / periods
    sd = ex.std(ddof=1)
    sr = float(ex.mean() / sd * np.sqrt(periods)) if sd > 0 else float("nan")
    years = len(r) / periods
    se = float(np.sqrt((1 + sr ** 2 / 2) / years)) if years > 0 else float("nan")
    return {"sharpe": sr, "std_error": se, "ci90": [sr - 1.645 * se, sr + 1.645 * se], "years": years}


def sortino(r, mar: float = 0.0, periods: int = 1) -> float:
    dd = downside_deviation(r, mar / periods, periods)
    return float((np.mean(r) * periods - mar) / dd) if dd > 0 else float("nan")


def calmar(values, periods: int = 1) -> float:
    m = max_drawdown(values)
    return float(cagr(values, periods) / abs(m)) if m < 0 else float("nan")


def series_report(r, periods: int = 12, rf: float = 0.0, benchmark=None) -> Dict[str, float]:
    """Full metric set for one historical return series (back-test, spec 2)."""
    r = np.asarray(r, float)
    v = np.concatenate([[1.0], np.cumprod(1 + r)])
    out = {
        "cumulative_return": float(v[-1] - 1), "annualised_return": cagr(v, periods),
        "volatility": volatility(r, periods), "downside_deviation": downside_deviation(r, 0.0, periods),
        "max_drawdown": max_drawdown(v), "recovery_periods": recovery_time(v), "ulcer_index": ulcer_index(v),
        "var95_parametric": var_parametric(r), "var95_cornish_fisher": var_cornish_fisher(r),
        "var95_historical": var_historical(r), "cvar95": cvar(r),
        "sharpe": sharpe(r, rf, periods), "sortino": sortino(r, 0.0, periods), "calmar": calmar(v, periods),
    }
    if benchmark is not None:
        b = np.asarray(benchmark, float)
        out.update(tracking_error=tracking_error(r, b, periods), tracking_difference=tracking_difference(r, b, periods),
                   information_ratio=information_ratio(r, b, periods), beta=beta(r, b), capture=capture(r, b))
    return out


# ------------------------------------------------------------------ goal (retirement) metrics

def gamma_for(persona, prov=None) -> float:
    opts = getattr(persona, "options", {}) or {}
    if "crra_gamma" in opts:
        return float(opts["crra_gamma"])
    import snapshots as snap
    table = prov.assumption("crra_gamma_by_max_volatility") if prov else \
        snap.assumptions()["crra_gamma_by_max_volatility"]["value"]
    for ceiling, g in table:
        if persona.max_volatility <= ceiling + 1e-12:
            return float(g)
    return float(table[-1][1])

def crra_ce(c, gamma: float) -> float:
    """Certainty equivalent U^-1(E[U(c)]), U(c) = c^(1-gamma)/(1-gamma) (log utility at gamma=1)."""
    c = np.maximum(np.asarray(c, float).ravel(), 1.0)
    if abs(gamma - 1) < 1e-9:
        return float(np.exp(np.mean(np.log(c))))
    return float(np.mean(c ** (1 - gamma)) ** (1 / (1 - gamma)))


def spending_capacity(extra: dict, persona) -> np.ndarray:
    """Per path: (real spending met in retirement + after-tax real wealth at horizon) / retirement years."""
    need = extra["need_by_year"]
    total_need = extra.get("need_total_by_path", need.sum())  # per path when a withdrawal rule varies spending
    met = np.maximum(total_need - extra["unmet_total_by_path"], 0.0)
    years_ret = max(1, int((need > 0).sum()))
    return (met + extra["after_tax_paths"][:, -1]) / years_ret


def goal_report(result, persona, gamma: float, ages=(60, 70, 80, 90)) -> Dict[str, object]:
    x = result.extra
    paths = x["after_tax_paths"]
    unmet_total = x["unmet_total_by_path"]
    first = x["first_unmet_year"]
    failed = x["failed_by_path"]
    pct = {}
    for a in ages:
        t = a - persona.age
        if 0 <= t < paths.shape[1]:
            pct[str(a)] = {f"p{q}": float(np.quantile(paths[:, t], q / 100)) for q in (10, 50, 60, 70, 80, 90)}
    ruin_age = {str(a): float(((first >= 0) & (first < a - persona.age)).mean()) for a in ages}
    cap = spending_capacity(x, persona)
    return {
        "ruin_probability": float(failed.mean()),
        "ruin_probability_by_age": ruin_age,
        "shortfall_given_ruin": float(unmet_total[failed].mean()) if failed.any() else 0.0,
        "median_first_shortfall_age": int(persona.age + np.median(first[failed])) if failed.any() else None,
        "wealth_percentiles": pct,
        "ce_spending": crra_ce(cap, gamma),
        "mean_spending_capacity": float(cap.mean()),
        "crra_gamma": gamma,
    }


def portfolio_sim_report(returns: np.ndarray, weights: np.ndarray, expense: np.ndarray, rf: float = 0.0):
    """Metrics of a fixed-mix portfolio on simulated annual returns (paths, years, products), net of fees."""
    rp = (returns - expense) @ weights  # (paths, years)
    v = np.concatenate([np.ones((rp.shape[0], 1)), np.cumprod(1 + rp, axis=1)], axis=1)
    mdd = max_drawdown(v)
    return {
        "volatility": volatility(rp), "downside_deviation": downside_deviation(rp),
        "var95_parametric": var_parametric(rp), "var95_cornish_fisher": var_cornish_fisher(rp),
        "var95_historical": var_historical(rp), "cvar95": cvar(rp),
        "max_drawdown_median": float(np.median(mdd)), "max_drawdown_p10": float(np.quantile(mdd, 0.1)),
        "ulcer_index_median": float(np.median([ulcer_index(p) for p in v[: min(len(v), 500)]])),
        "sharpe": sharpe(rp.mean(axis=0) if rp.ndim > 1 else rp, rf, 1)["sharpe"],
        "sortino": sortino(rp, 0.0, 1),
    }


def sustainable_spending(evaluate_fn, persona, target_ruin: float = 0.10, lo: float = 0.0,
                         hi: Optional[float] = None, tol: float = 250.0, max_iter: int = 14) -> float:
    """Highest real annual spending with P(ruin) <= target (bisection). evaluate_fn(spending) -> ruin prob."""
    hi = hi or 2.5 * max(persona.annual_spending_real, 1.0)
    if evaluate_fn(lo) > target_ruin:
        return 0.0
    for _ in range(max_iter):
        if hi - lo <= tol:
            break
        mid = (lo + hi) / 2
        if evaluate_fn(mid) <= target_ruin:
            lo = mid
        else:
            hi = mid
    return float(lo)
