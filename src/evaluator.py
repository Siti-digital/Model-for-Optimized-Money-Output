"""Evaluator (step 7): filter, rank, noise check, retain hurdle, verdict.

Every plan (candidate mix x retirement choices incl. the withdrawal strategy) has been simulated on the SAME random
paths (common random numbers), so differences come from the plans, not from luck.

1. Filter. A plan survives if
   - its success probability (spending met every year up to the evaluation age, default 90) >= the success target
     (persona.min_success_probability, default 80%);
   - it is not less safe than the current portfolio (CI): on the same futures, the share of paths where the CI lasts
     and the plan does not, minus the reverse, is above the tolerance (default 1 point) AND significant (one-sided
     paired z test, 1.645). A gap of a few paths out of thousands is noise, not a reason to reject a plan;
   - it respects the client's hard limits from the risk profile (volatility cap, equity range, commodity, gold
     and single-commodity caps) on its starting mix, and a glide path's end mix stays inside the equity band for the
     age it ends at (the lower of the profile minimum and the pension playbook's band) and under every cap.
     The CI is exempt from the weight caps (it is what the client already holds).
   Plans first-order stochastically dominated by another survivor (its sorted after-tax wealth at the evaluation
   age is never higher, and its success no higher) are dropped: a dominated plan can never win.
2. Rank survivors by certainty-equivalent spending (CES, below; the same yardstick as the retain hurdle and the step 5
   ledger), then by lower volatility. objective="p10" ranks by 10th-percentile wealth instead.
3. Noise check. Bootstrap the objective (500 resamples of the paths, the same resamples for every plan). A plan is
   statistically tied with the leader when the 90% band of the paired difference includes zero. Among tied plans
   the point estimate is noise, so it does not pick the winner (tie_break="risk_fit", the default):
   - if a tied plan keeps today's investments, it wins (only the retirement choices change);
   - otherwise the client's own risk level is estimated from the whole frontier: the best objective of each frontier
     mix (over the retirement choices) against its volatility, a least-squares parabola, and its peak within the
     risk limits. The tied plan closest to that volatility wins, the cheapest to switch to among equally close ones.
   The independent evaluation (evaluation/) found that the objective is nearly flat across the risk band for most
   clients, and that the former rule (the cheapest tied plan) put every moderate client at the top of the band
   whatever their age, wealth or income; before that, the leader's noisy point estimate made the advice flip.
   tie_break="switching_cost" (the cheapest tied plan) and "objective" (the leader) remain available.
4. Retain hurdle. CES: for each path, the level real spending it supports = the spending actually paid in retirement
   up to the evaluation age plus the after-tax wealth left at that age, spread evenly over those retirement years;
   the CES is the CRRA certainty equivalent across paths (risk aversion 3). If the winner's CES beats the CI's by less
   than the hurdle (default 2% of the CI's CES), the verdict is "retain CI".
5. Output: verdict, winner, runner-up, margins with 90% bands (paired bootstrap), and the reason in one sentence.
If nothing survives the filter, the verdict says no plan meets the target; the plans within the client's risk
limits are ranked as above (by the objective, the noise check and the risk level), since ranking them by success
alone pushes an underfunded client to the riskiest mix for a success rate far below the target either way. If no
plan is within the limits, every plan is ranked by success probability, then the 10th percentile.
The summary also gives the scope of the change ("retirement_choices" when under 5% of the portfolio moves) and the
gain split: today's investments with the best new retirement choices, against the winner.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import numpy as np

from models import EngineResult, Persona, Product, Ranked
from tax import COMMODITY_GUIDELINE, EQUITY_GUIDELINE, guideline

BALANCED_EQUITY_SHARE = 0.6
BAD_CASE_QUANTILE = 0.10


@dataclass
class EvalConfig:
    bootstrap: int = 500
    band: float = 0.90  # width of the bootstrap band
    hurdle: float = 0.02  # retain unless the winner's CES beats the CI's by this share
    crra: float = 3.0  # relative risk aversion for the certainty equivalent
    seed: int = 7
    tie_test: str = "paired"  # "paired": the band of the paired difference (same resampled paths) includes zero -
    #                           uses the common random numbers; "overlap": each plan's own band overlaps the leader's
    objective: str = "ce"  # rank by "ce" (certainty-equivalent spending, as the hurdle and the ledger) or "p10"
    # among tied plans: "risk_fit" (the plan closest to the risk level at which this client's objective peaks on the
    # frontier, then the cheapest), "switching_cost" (the cheapest) or "objective" (the leader)
    # "balance_sheet": among plans that are economically equivalent (statistically tied, or within `materiality` of
    # the leader's objective), the one whose equity share is closest to the household balance sheet's target
    # (src/balance_sheet.equity_target, Merton's rule with Social Security, pension and saving as bond-like wealth)
    # Default stays "risk_fit": "balance_sheet" was tested on 3 Dec (experiment E5) and rejected as the default: it
    # moved the 400-advisor survey cases further from advisors (mean |z| 0.50 -> 0.74) and cut distinct portfolios
    # from 10 to 8, because counting Social Security and pensions as bonds puts most clients at the top of the band.
    # E15 (3 Dec): "robust" = among tied plans, minimax regret over the firms' forecasts (src/robust.py), tested
    tie_break: str = field(default_factory=lambda: __import__("os").environ.get("MOMO_TIE_BREAK", "risk_fit"))
    materiality: float = 0.01  # objective gaps below this share of the leader's are economically irrelevant
    #                            (the step 5 ledger's materiality threshold; well inside the spread of the 11 firms)
    risk_fit_window: float = 0.005  # plans within this volatility of the closest one count as equally close
    success_tolerance: float = 0.01  # a plan may trail the CI's success by up to this before the noise test applies
    success_z: float = 1.645  # one-sided paired test: excluded only if significantly less safe than the CI
    extra: Dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]) -> "EvalConfig":
        d = dict(d or {})
        c = cls(**{k: d[k] for k in ("bootstrap", "band", "hurdle", "crra", "seed", "tie_test", "objective",
                                     "tie_break", "success_tolerance", "success_z", "risk_fit_window", "materiality") if k in d})
        if (not 50 <= c.bootstrap <= 5000 or not 0.5 <= c.band < 1 or not 0 <= c.hurdle < 1 or c.crra <= 0
                or c.tie_test not in ("overlap", "paired") or c.objective not in ("ce", "p10")
                or c.tie_break not in ("objective", "switching_cost", "risk_fit", "balance_sheet", "robust", "mid_band")
                or not 0 <= c.success_tolerance < 1 or c.success_z < 0 or not 0 <= c.materiality < 0.1):
            raise ValueError("Evaluator settings: bootstrap 50-5000, band 0.5-0.99, hurdle 0-1, crra > 0, "
                             "tie_test 'overlap' or 'paired', objective 'ce' or 'p10', tie_break 'objective', "
                             "'switching_cost', 'risk_fit', 'balance_sheet', 'robust' or 'mid_band', success_tolerance 0-1, success_z >= 0, "
                             "materiality 0-0.1.")
        return c


def exposures(weights: Dict[str, float], products: Dict[str, Product]) -> Dict[str, float]:
    eq = sum(w for p, w in weights.items() if products[p].asset_class == "equity")
    eq += BALANCED_EQUITY_SHARE * sum(w for p, w in weights.items() if products[p].asset_class == "balanced")
    singles = [w for p, w in weights.items() if products[p].single_commodity]
    return {
        "equity": eq,
        "commodity": sum(w for p, w in weights.items() if products[p].is_commodity),
        "gold": sum(w for p, w in weights.items() if products[p].asset_class == "gold"),
        "single_commodity": max(singles, default=0.0),
    }


def success_to(r: EngineResult, persona: Persona) -> float:
    """Share of paths whose spending is met every year up to the evaluation age."""
    eval_t = r.extra.get("eval_t", persona.horizon_age - persona.age)
    return float(np.mean(r.extra["fail_year"] >= eval_t))


def ok_paths(r: EngineResult, persona: Persona) -> np.ndarray:
    eval_t = r.extra.get("eval_t", persona.horizon_age - persona.age)
    return np.asarray(r.extra["fail_year"]) >= eval_t


def less_safe(r: EngineResult, ci: Optional[EngineResult], persona: Persona, cfg: "EvalConfig") -> Dict[str, Any]:
    """Is the plan less likely than the CI to last to the evaluation age, beyond noise? Paired on the same futures:
    d_i = CI ok - plan ok; less safe only if the gap is above the tolerance AND significant (one-sided z test)."""
    if ci is None:
        return {"gap": 0.0, "z": 0.0, "less_safe": False}
    a, b = ok_paths(ci, persona).astype(float), ok_paths(r, persona).astype(float)
    d = a - b
    gap = float(d.mean())
    se = float(d.std(ddof=1) / np.sqrt(len(d))) if len(d) > 1 else 0.0
    z = gap / se if se > 0 else (np.inf if gap > 0 else 0.0)
    return {"gap": gap, "z": float(z), "less_safe": bool(gap > cfg.success_tolerance and z > cfg.success_z)}


def glide_end(r: EngineResult, products: Dict[str, Product], persona: Persona) -> Optional[Dict[str, Any]]:
    """For a glide path: the mix it ends on, its age, and the equity floor that applies there (the lower of the
    client's profile minimum and the pension playbook's band for that age)."""
    g = r.candidate.glide
    if not g or r.candidate.is_ci:
        return None
    age = persona.age + int(g["years"])
    lo, _ = guideline(EQUITY_GUIDELINE, age)
    return {"age": age, "x": exposures(g["end_weights"], products), "floor": min(persona.equity_min, lo)}


def rule_checks(persona: Persona, r: EngineResult, products: Dict[str, Product], ci_success: float,
                ci: Optional[EngineResult] = None, cfg: Optional["EvalConfig"] = None) -> List[dict]:
    x = exposures(r.candidate.weights, products)
    eps = 1e-6
    s = success_to(r, persona)
    cfg = cfg or EvalConfig()
    ls = less_safe(r, ci, persona, cfg) if ci is not None and ci is not r else None
    ge = glide_end(r, products, persona)
    extra = []
    if ge:
        xe = ge["x"]
        extra.append({"rule": "glide_end", "value": xe["equity"], "threshold": [ge["floor"], persona.equity_max],
                      "age": ge["age"],
                      "pass": (ge["floor"] - eps <= xe["equity"] <= persona.equity_max + eps
                               and xe["commodity"] <= persona.max_commodity_weight + eps
                               and xe["gold"] <= persona.max_gold_weight + eps
                               and xe["single_commodity"] <= persona.max_single_commodity_weight + eps)})
    return extra + [
        {"rule": "volatility", "value": r.portfolio_volatility, "threshold": persona.max_volatility,
         "pass": r.portfolio_volatility <= persona.max_volatility + eps},
        {"rule": "success", "value": s, "threshold": persona.min_success_probability,
         "pass": s >= persona.min_success_probability},
        {"rule": "success_vs_ci", "value": s, "threshold": ci_success,
         "gap": ls["gap"] if ls else 0.0, "z": ls["z"] if ls else 0.0,
         "pass": (not ls["less_safe"]) if ls else s >= ci_success - 1e-12},
        {"rule": "equity", "value": x["equity"], "threshold": [persona.equity_min, persona.equity_max],
         "pass": persona.equity_min - eps <= x["equity"] <= persona.equity_max + eps},
        {"rule": "commodity", "value": x["commodity"], "threshold": persona.max_commodity_weight,
         "pass": x["commodity"] <= persona.max_commodity_weight + eps},
        {"rule": "gold", "value": x["gold"], "threshold": persona.max_gold_weight,
         "pass": x["gold"] <= persona.max_gold_weight + eps},
        {"rule": "single_commodity", "value": x["single_commodity"], "threshold": persona.max_single_commodity_weight,
         "pass": x["single_commodity"] <= persona.max_single_commodity_weight + eps},
    ]


RULE_TEXT = {
    "volatility": lambda c: f"volatility {c['value']:.1%} > limit {c['threshold']:.1%}",
    "success": lambda c: f"success {c['value']:.0%} < target {c['threshold']:.0%}",
    "success_vs_ci": lambda c: (f"success {c['value']:.1%} < current portfolio's {c['threshold']:.1%} "
                                f"(significantly, beyond the tolerance)"),
    "glide_end": lambda c: (f"glide path ends at {c['value']:.0%} equity at {c.get('age')}, outside "
                            f"{c['threshold'][0]:.0%}-{c['threshold'][1]:.0%} (or above a commodity cap)"),
    "equity": lambda c: f"equity {c['value']:.0%} outside the profile's {c['threshold'][0]:.0%}-{c['threshold'][1]:.0%}",
    "commodity": lambda c: f"commodities {c['value']:.0%} > cap {c['threshold']:.0%}",
    "gold": lambda c: f"gold {c['value']:.0%} > cap {c['threshold']:.0%}",
    "single_commodity": lambda c: f"single commodity {c['value']:.0%} > cap {c['threshold']:.0%}",
}
CI_EXEMPT = ("equity", "commodity", "gold", "single_commodity", "success_vs_ci", "glide_end")
# Rules about outcomes (how long the money lasts) rather than the client's risk limits: the only rules relaxed when
# no plan passes them all.
OUTCOME_RULES = ("success", "success_vs_ci")


def warnings_for(persona: Persona, r: EngineResult, products: Dict[str, Product]) -> List[str]:
    out = []
    x = exposures(r.candidate.weights, products)
    lo, hi = guideline(EQUITY_GUIDELINE, persona.age)
    if not lo - 1e-9 <= x["equity"] <= hi + 1e-9:
        out.append(f"equity {x['equity']:.0%} outside the pension playbook's {lo:.0%}-{hi:.0%} for age {persona.age}")
    clo, chi = guideline(COMMODITY_GUIDELINE, persona.age)
    if x["commodity"] > chi + 1e-9:
        out.append(f"commodities {x['commodity']:.0%} above the playbook's {clo:.0%}-{chi:.0%} for age {persona.age}")
    if r.penalties_mean > 1:
        out.append(f"early-withdrawal penalties ~${r.penalties_mean:,.0f} on average")
    irmaa = r.extra.get("irmaa_total_median", 0.0)
    if irmaa > 1:
        out.append(f"Medicare IRMAA surcharges ~${irmaa:,.0f} over the plan (median), already counted as spending")
    return out


def wealth_at_eval(r: EngineResult, paths: np.ndarray, persona: Persona) -> np.ndarray:
    return paths[:, r.extra.get("eval_t", paths.shape[1] - 1)]


# How a path's consumption is scored (experiment E8, 3 Dec 2026). "time_separable": utility is taken of each
# year's consumption and then averaged (standard time-separable CRRA, as in Merton's lifecycle model): the Y retirement
# years to the evaluation age at the spending actually paid, then the wealth left at that age consumed evenly over the
# L planning years after it. "pooled" (the former rule): paid spending and leftover wealth were added into ONE level
# before the utility was taken; because paid spending is almost the same on every path, that averaging diluted the
# risk aversion on the risky part (leftover wealth) to an effective 0.05-0.8 instead of 2-5, which made the objective
# nearly flat inside the risk band and pushed choices to the top of it.
CE_FORM = __import__("os").environ.get("MOMO_CE_FORM", "pooled")  # experiments override by env; "time_separable" is built and tested but NOT the default: with the wealth left at 90 consumed
# over the 5 years to 95, its marginal utility is near zero, so calibration cases C1, C3, C4, C5 turn to "retain".
# How to value wealth left at the evaluation age (longevity past the horizon, bequest) is a finance decision.


def level_spending(r: EngineResult, w_eval: np.ndarray, gamma: Optional[float] = None,
                   form: Optional[str] = None) -> np.ndarray:
    """Per-path level real spending whose utility equals the path's average yearly utility, so the CRRA certainty
    equivalent across paths of these levels is the certainty equivalent of the whole consumption stream.
    $1/yr floors keep the utility finite on paths that ran out."""
    Y = max(int(r.extra.get("ret_years_to_eval", 0)), 1)
    funded = np.asarray(r.extra.get("funded_to_eval", 0.0), dtype=float)
    w = np.maximum(np.asarray(w_eval, dtype=float), 0.0)
    if (form or CE_FORM) == "pooled" or gamma is None:
        return np.maximum((funded + w) / Y, 1.0)
    L = max(int(__import__("os").environ.get("MOMO_CE_YEARS_AFTER") or r.extra.get("years_after_eval", 1)), 1)
    c = np.maximum(funded / Y, 1.0)  # level yearly spending actually paid (lower on paths that ran short)
    # after the evaluation age the household lives on its guaranteed income (Social Security, pension; real, mean of
    # the futures at that age) plus the wealth left, drawn evenly over the remaining years. Without the guaranteed
    # income a path that ran out was scored as living on $1 a year, so the engine bought success at any risk
    # (underfunded survey couples went to the top of the band: E8b, 4 Dec)
    t = int(r.extra.get("eval_t", 0))
    g = 0.0
    for k in ("ss_by_age", "pension_by_age"):
        arr = r.extra.get(k)
        if arr is not None and len(arr):
            g += float(np.asarray(arr)[min(t, len(arr) - 1)])
    b = np.maximum(w / L + g, 1.0)
    if abs(gamma - 1.0) < 1e-9:
        return np.exp((Y * np.log(c) + L * np.log(b)) / (Y + L))
    e = 1.0 - gamma
    return ((Y * c ** e + L * b ** e) / (Y + L)) ** (1.0 / e)


def _ce_of(c: np.ndarray, gamma: float, axis=None):
    if abs(gamma - 1.0) < 1e-9:
        return np.exp(np.mean(np.log(c), axis=axis))
    return np.mean(c ** (1 - gamma), axis=axis) ** (1 / (1 - gamma))


def certainty_equivalent_spending(r: EngineResult, w_eval: np.ndarray, gamma: float) -> float:
    """CRRA certainty equivalent of per-path level spending."""
    return float(_ce_of(level_spending(r, w_eval, gamma), gamma))


def _fsd_dominated(a: np.ndarray, b: np.ndarray) -> bool:
    """True if b first-order stochastically dominates a (sorted b >= sorted a everywhere, > somewhere)."""
    sa, sb = np.sort(a), np.sort(b)
    return bool(np.all(sb >= sa - 1e-9) and np.any(sb > sa + 1e-9))


def risk_fit(points: List[tuple]) -> Optional[Dict[str, Any]]:
    """The volatility at which a client's objective peaks, from the frontier mixes: (volatility, best objective of
    that mix over the retirement choices) points, a least-squares parabola, its peak inside the points' range (an
    end point if the curve is not concave). Near-identical plans differ by simulation noise; the fitted curve uses
    every mix at once, so the risk level it gives does not hinge on one lucky point."""
    pts = sorted((float(v), float(o)) for v, o in points if np.isfinite(o))
    if len(pts) < 3 or pts[-1][0] - pts[0][0] < 1e-4:
        return None
    v = np.array([p[0] for p in pts])
    o = np.array([p[1] for p in pts])
    scale = max(abs(o).max(), 1.0)
    a, b, c = np.polyfit(v, o / scale, 2)
    lo, hi = float(v.min()), float(v.max())
    f = lambda x: a * x * x + b * x + c  # noqa: E731
    if a < 0:
        peak = float(np.clip(-b / (2 * a), lo, hi))
    else:
        peak = lo if f(lo) >= f(hi) else hi
    span = (f(peak) - min(f(lo), f(hi))) * scale
    return {"target_volatility": peak, "range": [lo, hi], "points": [[x, y] for x, y in pts],
            "coef": [float(a * scale), float(b * scale), float(c * scale)],
            "gain_over_worst_end": float(span)}


def breakeven_age(plan: np.ndarray, ci: np.ndarray, age0: int) -> Optional[int]:
    """Age from which the plan stays ahead of the current portfolio for good: the first year t after which the
    median of the PAIRED wealth difference (same future, plan minus CI) is never negative again, and the plan holds
    money then. Paired, because both plans face the same markets; lasting, because a first touch that is lost again
    is not a recovery of the transition cost (audit finding 3: the earlier rule, first year the two medians cross,
    gave t=6 where the lasting paired crossing is t=49). None if the plan is never lastingly ahead."""
    d = np.median(plan - ci, axis=0)
    behind = np.nonzero(d < -1e-6)[0]
    t = 0 if len(behind) == 0 else int(behind[-1]) + 1
    if t >= len(d) or np.median(plan[:, t]) <= 0:
        return None
    return int(age0 + t)


def turnover(a: Dict[str, float], b: Dict[str, float]) -> float:
    """Share of the portfolio that changes between two household mixes (half the sum of absolute differences)."""
    keys = set(a) | set(b)
    return 0.5 * float(sum(abs(a.get(k, 0.0) - b.get(k, 0.0)) for k in keys))


def evaluate_all(persona: Persona, products: Dict[str, Product], results: List[EngineResult],
                 paths: Dict[str, np.ndarray], ci_label: str, config: Optional[EvalConfig] = None,
                 risk_curve_mixes: Optional[set] = None, equity_target: Optional[float] = None,
                 robust_scores: Optional[Dict[str, float]] = None):
    """Return (ranked plans: winner first, then the rest; summary with the verdict)."""
    cfg = config or EvalConfig()
    by_label = {r.candidate.label: r for r in results}
    ci = by_label[ci_label]
    ci_success = success_to(ci, persona)
    ranked: List[Ranked] = []
    for r in results:
        if r.candidate.label != ci_label:
            r.breakeven_age = breakeven_age(paths[r.candidate.label], paths[ci_label], persona.age)
        checks = rule_checks(persona, r, products, ci_success, ci=ci, cfg=cfg)
        if r.candidate.is_ci:
            checks = [{**c, "pass": True} if c["rule"] in CI_EXEMPT else c for c in checks]
        reasons = [RULE_TEXT[c["rule"]](c) for c in checks if not c["pass"]]
        ranked.append(Ranked(result=r, feasible=not reasons, reasons=reasons,
                             warnings=warnings_for(persona, r, products)))
        r.extra["rules"] = checks
        r.extra["success_to_eval"] = success_to(r, persona)

    W = {x.result.candidate.label: wealth_at_eval(x.result, paths[x.result.candidate.label], persona) for x in ranked}
    survivors = [x for x in ranked if x.feasible]
    fallback = not survivors

    # Dominance: drop survivors that another survivor first-order stochastically dominates.
    dominated = set()
    for x in survivors:
        for y in survivors:
            if y is x or y.result.candidate.label in dominated:
                continue
            if (_fsd_dominated(W[x.result.candidate.label], W[y.result.candidate.label])
                    and success_to(y.result, persona) >= success_to(x.result, persona)):
                dominated.add(x.result.candidate.label)
                x.reasons.append(f"dominated by {y.result.candidate.label}")
                break
    # No plan meets the success rules: rank the plans that still respect the client's risk limits (only the
    # outcome rules are relaxed); a plan outside the risk profile is offered only when no plan is inside it.
    # (the current portfolio's exemptions are already applied to its stored checks)
    risk_ok = [x for x in ranked
               if all(c["pass"] for c in x.result.extra["rules"] if c["rule"] not in OUTCOME_RULES)]
    fallback_within_limits = bool(risk_ok)
    pool = ([x for x in survivors if x.result.candidate.label not in dominated] if not fallback
            else (risk_ok or list(ranked)))

    n = next(iter(paths.values())).shape[0]
    rng = np.random.default_rng(cfg.seed)
    if n % 2 == 0:
        # the futures come in antithetic pairs (path i and its mirror i + n/2): resample the pairs, not single
        # paths, or the bootstrap ignores the variance reduction and its bands are ~40% too wide (audit finding 8)
        j = rng.integers(0, n // 2, size=(cfg.bootstrap, n // 2))
        idx = np.concatenate([j, j + n // 2], axis=1)
    else:
        idx = rng.integers(0, n, size=(cfg.bootstrap, n))
    q_lo, q_hi = (1 - cfg.band) / 2, 1 - (1 - cfg.band) / 2
    boot, band = {}, {}
    for x in pool + ([] if any(x.result.candidate.label == ci_label for x in pool) else
                     [next(y for y in ranked if y.result.candidate.label == ci_label)]):
        lab = x.result.candidate.label
        boot[lab] = np.quantile(W[lab][idx], BAD_CASE_QUANTILE, axis=1)
        band[lab] = (float(np.quantile(boot[lab], q_lo)), float(np.quantile(boot[lab], q_hi)))
    p10 = {lab: float(np.quantile(W[lab], BAD_CASE_QUANTILE)) for lab in W}
    ces = {lab: certainty_equivalent_spending(by_label[lab], W[lab], cfg.crra) for lab in W}
    vol = lambda x: x.result.portfolio_volatility  # noqa: E731
    # The ranking objective and its bootstrap (same resampled paths for every plan: paired differences)
    if cfg.objective == "ce":
        obj = ces
        oboot, oband = {}, {}
        for lab in boot:
            ob = _ce_of(level_spending(by_label[lab], W[lab], cfg.crra)[idx], cfg.crra, axis=1)
            oboot[lab] = ob
            oband[lab] = (float(np.quantile(ob, q_lo)), float(np.quantile(ob, q_hi)))
    else:
        obj, oboot, oband = p10, boot, band

    # The client's own risk level: where the objective peaks across the frontier mixes within the risk limits.
    fit = None
    bs_mode = cfg.tie_break == "balance_sheet" and equity_target is not None
    if cfg.tie_break in ("risk_fit", "balance_sheet", "robust") and risk_curve_mixes:
        best_by_mix: Dict[str, tuple] = {}
        for x in risk_ok:
            m = x.result.candidate.mix
            if m in risk_curve_mixes and x.result.candidate.glide is None:
                o = obj[x.result.candidate.label]
                if m not in best_by_mix or o > best_by_mix[m][1]:
                    best_by_mix[m] = (vol(x), o)
        fit = risk_fit(list(best_by_mix.values()))
    # No plan meets the target: under risk_fit the plans within the risk limits are ranked like survivors (by the
    # objective, with the noise check), not by success alone, which pushes an underfunded client to the most
    # risky mix for a success rate that stays far below the target either way.
    rank_by_success = fallback and not (cfg.tie_break in ("risk_fit", "balance_sheet", "robust", "mid_band")
                                         and fallback_within_limits)
    if rank_by_success:
        order = sorted(pool, key=lambda x: (-round(success_to(x.result, persona), 4), -p10[x.result.candidate.label]))
        tied = []
    else:
        order = sorted(pool, key=lambda x: (-obj[x.result.candidate.label], vol(x)))
        lead_lab = order[0].result.candidate.label
        lead = oband[lead_lab]
        if cfg.tie_test == "paired":
            def tied_with_lead(lab):
                if lab == lead_lab:
                    return True
                d = oboot[lead_lab] - oboot[lab]
                return float(np.quantile(d, q_lo)) <= 0.0
            tied = [x for x in order if tied_with_lead(x.result.candidate.label)]
            if bs_mode:  # also economically equivalent: within the materiality threshold of the leader
                lead_obj = obj[lead_lab]
                tied += [x for x in order if x not in tied
                         and lead_obj - obj[x.result.candidate.label] <= cfg.materiality * abs(lead_obj)]
        else:
            tied = [x for x in order
                    if oband[x.result.candidate.label][0] <= lead[1] and oband[x.result.candidate.label][1] >= lead[0]]
        ci_tied = [x for x in tied if x.result.candidate.is_ci]
        eqs = lambda x: exposures(x.result.candidate.weights, products)["equity"]  # noqa: E731
        if cfg.tie_break in ("risk_fit", "balance_sheet", "robust", "mid_band") and ci_tied:
            # today's investments are as good as anything else: keep them (only the retirement choices change)
            pick = max(ci_tied, key=lambda x: obj[x.result.candidate.label])
        elif cfg.tie_break == "robust" and robust_scores and any(x.result.candidate.label in robust_scores
                                                                for x in tied):
            # minimax regret over the firms' forecasts (src/robust.robust_tie_scores)
            scored = [x for x in tied if x.result.candidate.label in robust_scores]
            pick = max(scored, key=lambda x: (robust_scores[x.result.candidate.label], -x.result.switching_cost))
        elif bs_mode:
            near = min(abs(eqs(x) - equity_target) for x in tied)
            close = [x for x in tied if abs(eqs(x) - equity_target) <= near + 0.01]
            pick = min(close, key=lambda x: (x.result.switching_cost, -obj[x.result.candidate.label], vol(x)))
        elif cfg.tie_break == "mid_band":
            # among plans the evidence cannot separate, the one nearest the middle of the client's own stock range
            # (advisor practice: when the numbers do not decide, follow the risk profile, not its edge)
            mid = 0.5 * (persona.equity_min + persona.equity_max)
            near = min(abs(eqs(x) - mid) for x in tied)
            close = [x for x in tied if abs(eqs(x) - mid) <= near + 0.01]
            pick = min(close, key=lambda x: (x.result.switching_cost, -obj[x.result.candidate.label], vol(x)))
        elif cfg.tie_break in ("risk_fit", "balance_sheet", "robust") and fit:
            tv = fit["target_volatility"]
            near = min(abs(vol(x) - tv) for x in tied)
            close = [x for x in tied if abs(vol(x) - tv) <= near + cfg.risk_fit_window]
            pick = min(close, key=lambda x: (x.result.switching_cost, -obj[x.result.candidate.label], vol(x)))
        elif cfg.tie_break in ("switching_cost", "risk_fit", "balance_sheet", "robust"):
            pick = min(tied, key=lambda x: (x.result.switching_cost, -obj[x.result.candidate.label], vol(x)))
        else:  # the leader: switching costs are already inside every plan's outcomes, so they are not counted twice
            pick = order[0]
        order = [pick] + [x for x in order if x is not pick]
    # What the mid-range rule would pick among the same tied plans (recorded for comparison, not used)
    mid_pick = None
    if tied:
        ci_t = [x for x in tied if x.result.candidate.is_ci]
        if ci_t:
            mid_pick = max(ci_t, key=lambda x: obj[x.result.candidate.label])
        else:
            _eq = lambda x: exposures(x.result.candidate.weights, products)["equity"]  # noqa: E731
            _mid = 0.5 * (persona.equity_min + persona.equity_max)
            _near = min(abs(_eq(x) - _mid) for x in tied)
            mid_pick = min([x for x in tied if abs(_eq(x) - _mid) <= _near + 0.01],
                           key=lambda x: (x.result.switching_cost, -obj[x.result.candidate.label], vol(x)))
    for x in ranked:
        lab = x.result.candidate.label
        x.objective = obj[lab]
        x.tied_with_best = any(t is x for t in tied)
        b = band.get(lab)
        x.result.extra["p10_band"] = list(b) if b else None

    def margin_ce(a: str, b: str) -> Dict[str, float]:
        ga = _ce_of(level_spending(by_label[a], W[a], cfg.crra)[idx], cfg.crra, axis=1)
        gb = _ce_of(level_spending(by_label[b], W[b], cfg.crra)[idx], cfg.crra, axis=1)
        d = ga - gb
        return {"point": ces[a] - ces[b], "lo": float(np.quantile(d, q_lo)), "hi": float(np.quantile(d, q_hi))}

    def margin(a: str, b: str) -> Dict[str, float]:
        d = boot[a] - boot[b]
        return {"point": p10[a] - p10[b], "lo": float(np.quantile(d, q_lo)), "hi": float(np.quantile(d, q_hi))}

    best = order[0].result.candidate.label
    verdict = "switch"
    reason = ""
    winner = best
    if fallback:
        verdict = "no_plan_meets_target"
        reason = (f"No plan keeps the money lasting to {min(persona.evaluation_age, persona.horizon_age)} in at least "
                  f"{persona.min_success_probability:.0%} of futures; "
                  + (("the plan with the best risk-adjusted spending within the client's risk limits is shown"
                      if not rank_by_success else "the plan closest to the target within the client's risk limits is "
                      "shown") + ". Spending, retirement date or savings need to change to reach the target."
                     if fallback_within_limits else
                     "no plan is even within the client's risk limits, so the plan closest to the target is shown "
                     "and it is OUTSIDE the risk profile: review the limits before acting."))
    elif best == ci_label:
        verdict = "retain"
        reason = "The current portfolio ranks first after the noise check; switching would not help."
    else:
        gain = ces[best] - ces[ci_label]
        if gain < cfg.hurdle * ces[ci_label]:
            verdict = "retain"
            winner = ci_label
            reason = (f"The best alternative raises certainty-equivalent spending by only ${gain:,.0f}/yr "
                      f"({gain / ces[ci_label]:.1%}), below the {cfg.hurdle:.0%} hurdle, so the client keeps the "
                      f"current portfolio.")
        else:
            n_tied = len(tied)
            what = ("risk-adjusted (certainty-equivalent) spending" if cfg.objective == "ce" else
                    f"bad-case wealth at {min(persona.evaluation_age, persona.horizon_age)}")
            if cfg.tie_break == "objective":
                how = "it has the highest point estimate of those"
            elif cfg.tie_break == "robust" and robust_scores and best in robust_scores \
                    and not by_label[best].candidate.is_ci:
                how = ("it has the smallest worst-case shortfall from the best of them across the firms' forecasts "
                       "(minimax regret)")
            elif bs_mode and not by_label[best].candidate.is_ci:
                how = (f"it is the one whose stock share is closest to the {equity_target:.0%} the household balance "
                       f"sheet points to")
            elif cfg.tie_break in ("risk_fit", "balance_sheet", "robust") and fit and not by_label[best].candidate.is_ci:
                how = (f"it is the one closest to the risk level at which this client's risk-adjusted spending "
                       f"peaks, volatility {fit['target_volatility']:.1%}")
            elif cfg.tie_break in ("risk_fit", "balance_sheet", "robust") and by_label[best].candidate.is_ci:
                how = "it keeps today's investments"
            else:
                how = "it has the lowest switching cost of those"
            reason = (f"It has the best {what}"
                      + (f" ({n_tied} plans are statistically tied with it after the noise check"
                         + (f" or within {cfg.materiality:.0%} of it" if bs_mode else "") + f"; {how})"
                         if n_tied > 1 else "")
                      + f", and raises certainty-equivalent spending by ${gain:,.0f}/yr ({gain / ces[ci_label]:.1%}) "
                        f"over the current portfolio.")
    if winner != order[0].result.candidate.label:  # retain: the CI goes first
        ci_r = next(x for x in ranked if x.result.candidate.label == ci_label)
        order = [ci_r] + [x for x in order if x is not ci_r]
    runner = next((x.result.candidate.label for x in order[1:]), None)
    if runner is None and not fallback:
        # Only the winner is left after dominance: the runner-up is the best dominated survivor, else the CI.
        rest = sorted((x for x in survivors if x.result.candidate.label != winner),
                      key=lambda x: (-p10[x.result.candidate.label], vol(x)))
        runner = rest[0].result.candidate.label if rest else (ci_label if winner != ci_label else None)
    for i, x in enumerate(order, 1):
        x.rank = i
        if fallback:
            x.reasons.insert(0, "NO FEASIBLE PLAN - fallback ranking")

    for lab in (winner, runner, ci_label):
        if lab and lab not in boot:
            boot[lab] = np.quantile(W[lab][idx], BAD_CASE_QUANTILE, axis=1)
            band[lab] = (float(np.quantile(boot[lab], q_lo)), float(np.quantile(boot[lab], q_hi)))
    # Where the gain comes from: today's investments with the best new retirement choices, against the winner.
    ci_mix = [x for x in ranked if x.result.candidate.is_ci and x.result.candidate.label != ci_label]
    keep = max(ci_mix, key=lambda x: ces[x.result.candidate.label]) if ci_mix else None
    keep_lab = keep.result.candidate.label if keep else None
    total_gain = ces[winner] - ces[ci_label]
    from_choices = (ces[keep_lab] - ces[ci_label]) if keep_lab else None
    gain_split = {"keep_investments_label": keep_lab,
                  "keep_investments_feasible": bool(keep.feasible) if keep else None,
                  "keep_investments_why_not": "; ".join(keep.reasons) if keep and not keep.feasible else "",
                  "total": total_gain, "from_retirement_choices": from_choices,
                  "from_investments": (total_gain - from_choices) if from_choices is not None else None}
    win_c = by_label[winner].candidate
    moved = 0.0 if win_c.is_ci else turnover(win_c.weights, ci.candidate.weights)
    scope = ("none" if verdict == "retain" else
             "retirement_choices" if moved < 0.05 else
             "investments" if (from_choices is not None and from_choices <= 0.0) else "both")
    if verdict == "switch" and scope == "retirement_choices":
        reason = ("Keep today's investments" + (" (under 5% of the portfolio changes)" if moved > 0 else "")
                  + " and change the retirement choices. " + reason)
    summary = {
        "verdict": verdict,
        "scope": scope,
        "investments_change": moved,
        "gain_split": gain_split,
        "risk_fit": fit,
        "winner_label": winner,
        "runner_up_label": runner,
        "reason": reason,
        "metric": "ce_spending" if cfg.objective == "ce" else "p10_wealth",
        "margin_ce_vs_ci": margin_ce(winner, ci_label) if winner != ci_label else None,
        "margin_ce_vs_runner_up": margin_ce(winner, runner) if runner else None,
        "evaluation_age": min(persona.evaluation_age, persona.horizon_age),
        "success_target": persona.min_success_probability,
        "ci_success": ci_success,
        "margin_vs_runner_up": margin(winner, runner) if runner else None,
        "margin_vs_ci": margin(winner, ci_label) if winner != ci_label else None,
        "bands": {lab: band[lab] for lab in (winner, runner, ci_label) if lab},
        "p10": {lab: p10[lab] for lab in (winner, runner, ci_label) if lab},
        "ces": {lab: ces[lab] for lab in (winner, runner, ci_label) if lab},
        "ces_gain_vs_ci": ces[best] - ces[ci_label],
        # does the verdict depend on the risk-aversion choice? the leader's gain over the CI at other levels
        "ce_gain_by_gamma": {str(g): (certainty_equivalent_spending(by_label[best], W[best], g)
                                      / certainty_equivalent_spending(by_label[ci_label], W[ci_label], g) - 1)
                             for g in (1.0, 2.0, 3.0, 5.0)},
        "hurdle": cfg.hurdle,
        "n_survivors": len(survivors),
        "n_dominated": len(dominated),
        "n_tied": len(tied),
        "tied_labels": [x.result.candidate.label for x in tied],
        "mid_band_pick": mid_pick.result.candidate.label if mid_pick is not None else None,
        "config": {"bootstrap": cfg.bootstrap, "band": cfg.band, "hurdle": cfg.hurdle, "crra": cfg.crra,
                   "tie_test": cfg.tie_test, "objective": cfg.objective, "tie_break": cfg.tie_break,
                   "success_tolerance": cfg.success_tolerance, "success_z": cfg.success_z,
                   "risk_fit_window": cfg.risk_fit_window, "materiality": cfg.materiality},
        "equity_target": equity_target if bs_mode else None,
        "fallback": fallback,
        "fallback_within_limits": fallback_within_limits if fallback else None,
        "objective": (f"Survivors: success to {min(persona.evaluation_age, persona.horizon_age)} >= "
                      f"{persona.min_success_probability:.0%}, and not less safe than the current portfolio (a gap above "
                      f"{cfg.success_tolerance:.0%} that is also significant on the same futures); glide paths must end "
                      f"inside the equity band for that age; ranked by "
                      + ("certainty-equivalent spending (risk aversion {:g})".format(cfg.crra) if cfg.objective == "ce"
                         else f"10th-percentile after-tax wealth at {min(persona.evaluation_age, persona.horizon_age)}")
                      + ", then lower volatility; plans whose "
                      + ("paired difference with the leader" if cfg.tie_test == "paired" else "bootstrap band")
                      + f" ({cfg.band:.0%}) " + ("includes zero" if cfg.tie_test == "paired" else "overlaps the leader's")
                      + " are tied, and "
                      + ("the cheapest to switch wins" if cfg.tie_break == "switching_cost" else
                         "the leader wins" if cfg.tie_break == "objective" else
                         "today's investments win if tied, else the plan closest to the risk level where the "
                         "client's objective peaks on the frontier (then the cheapest to switch to)")
                      + f"; retain unless certainty-equivalent spending rises by {cfg.hurdle:.0%}."),
    }
    others = [] if rank_by_success else [x for x in ranked if not any(x is o for o in order)]
    return order + others, summary
