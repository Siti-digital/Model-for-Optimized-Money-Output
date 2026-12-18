"""Evaluator: filters candidates on hard limits, then ranks.

Hard limits (a plan failing any is rejected):
1. Portfolio volatility <= persona.max_volatility.
2. P(spending met every year to horizon) >= persona.min_success_probability.
3. Commodities (gold included) <= persona.max_commodity_weight       (commodities playbook: 5-10%).
4. Gold / precious metals <= persona.max_gold_weight                 (playbook: 2-7% by profile).
5. Any single non-gold commodity <= persona.max_single_commodity_weight (playbook: ~2-3%).
The current portfolio is exempt from 3-5 only if it already breaches them (it is what the client holds).

Ranking: median after-tax real wealth at horizon age. Break-even age = first age where a candidate's
median after-tax wealth >= CI's.

Warnings (shown, never reject): equity share outside the playbook's age band, early-withdrawal
penalties, Roth conversions raising Medicare IRMAA, thin liquidity outside retirement accounts.
"""
from __future__ import annotations

from typing import Dict, List

import numpy as np

from models import EngineResult, Persona, Product, Ranked
from tax import COMMODITY_GUIDELINE, EQUITY_GUIDELINE, guideline

BALANCED_EQUITY_SHARE = 0.6  # a balanced product (e.g. variable annuity sub-accounts) counts as 60% equity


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


def rule_checks(persona: Persona, r: EngineResult, products: Dict[str, Product]) -> List[dict]:
    x = exposures(r.candidate.weights, products)
    eps = 1e-9
    return [
        {"rule": "volatility", "value": r.portfolio_volatility, "threshold": persona.max_volatility,
         "pass": r.portfolio_volatility <= persona.max_volatility + eps},
        {"rule": "success", "value": r.success_probability, "threshold": persona.min_success_probability,
         "pass": r.success_probability >= persona.min_success_probability},
        {"rule": "commodity", "value": x["commodity"], "threshold": persona.max_commodity_weight,
         "pass": x["commodity"] <= persona.max_commodity_weight + eps},
        {"rule": "gold", "value": x["gold"], "threshold": persona.max_gold_weight,
         "pass": x["gold"] <= persona.max_gold_weight + eps},
        {"rule": "single_commodity", "value": x["single_commodity"], "threshold": persona.max_single_commodity_weight,
         "pass": x["single_commodity"] <= persona.max_single_commodity_weight + eps},
    ]


RULE_TEXT = {
    "volatility": lambda c: f"volatility {c['value']:.1%} > limit {c['threshold']:.0%}",
    "success": lambda c: f"success {c['value']:.0%} < required {c['threshold']:.0%}",
    "commodity": lambda c: f"commodities {c['value']:.0%} > cap {c['threshold']:.0%}",
    "gold": lambda c: f"gold {c['value']:.0%} > cap {c['threshold']:.0%}",
    "single_commodity": lambda c: f"single commodity {c['value']:.0%} > cap {c['threshold']:.0%}",
}


def warnings_for(persona: Persona, r: EngineResult, products: Dict[str, Product]) -> List[str]:
    out = []
    x = exposures(r.candidate.weights, products)
    lo, hi = guideline(EQUITY_GUIDELINE, persona.age)
    if not lo - 1e-9 <= x["equity"] <= hi + 1e-9:
        out.append(f"equity {x['equity']:.0%} outside playbook range {lo:.0%}-{hi:.0%} for age {persona.age}")
    clo, chi = guideline(COMMODITY_GUIDELINE, persona.age)
    if x["commodity"] > chi + 1e-9:
        out.append(f"commodities {x['commodity']:.0%} above playbook range {clo:.0%}-{chi:.0%} for age {persona.age}")
    if r.penalties_mean > 1:
        out.append(f"early-withdrawal penalties ~${r.penalties_mean:,.0f} on average")
    if r.candidate.policy.roth_conversion_bracket:
        out.append("Roth conversions raise income: check Medicare IRMAA (2-year look-back)")
    return out


def evaluate_all(
    persona: Persona,
    products: Dict[str, Product],
    results: List[EngineResult],
    paths: Dict[str, np.ndarray],
    ci_label: str,
) -> List[Ranked]:
    ci_median = np.median(paths[ci_label], axis=0)
    ranked: List[Ranked] = []
    for r in results:
        med = np.median(paths[r.candidate.label], axis=0)
        if r.candidate.label != ci_label:
            ahead = np.nonzero((med >= ci_median) & (med > 0))[0]
            r.breakeven_age = int(persona.age + ahead[0]) if len(ahead) else None
        checks = rule_checks(persona, r, products)
        if r.candidate.is_ci:
            # The client already holds this mix; weight caps describe new advice, not existing holdings.
            checks = [c if c["rule"] in ("volatility", "success") else {**c, "pass": True} for c in checks]
        reasons = [RULE_TEXT[c["rule"]](c) for c in checks if not c["pass"]]
        ranked.append(Ranked(result=r, feasible=not reasons, reasons=reasons,
                             warnings=warnings_for(persona, r, products)))
        r.extra["rules"] = checks

    horizon = persona.horizon_age
    feasible = sorted(
        (x for x in ranked if x.feasible),
        key=lambda x: x.result.median_wealth_real[horizon],
        reverse=True,
    )
    if not feasible:
        # Nothing meets the hard limits. Rank by success probability, then median wealth,
        # and flag it: the client's goals need lower spending, later retirement or looser limits.
        fallback = sorted(
            ranked,
            key=lambda x: (round(x.result.success_probability, 2), x.result.median_wealth_real[horizon]),
            reverse=True,
        )
        for i, x in enumerate(fallback, 1):
            x.rank = i
            x.reasons.insert(0, "NO FEASIBLE PLAN - fallback ranking")
        return fallback
    for i, x in enumerate(feasible, 1):
        x.rank = i
    return feasible + [x for x in ranked if not x.feasible]
