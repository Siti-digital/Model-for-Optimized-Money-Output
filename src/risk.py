"""Client risk profile: questionnaire (willingness) + facts (capacity) -> profile -> hard limits.

Industry practice: the profile is the LOWER of risk tolerance (what the client is willing to take, from a
questionnaire) and risk capacity (what their situation can absorb: time to retirement, guaranteed income).
The profile then sets the limits the plan must respect: a volatility band, an equity range and commodity caps.

Volatility bands and equity ranges are this model's mapping (illustrative; a firm would use its house
model portfolios). Commodity caps come from the commodities playbook, "Typical advisory allocations":
conservative/retiree 0-5% total, 2-5% gold, <=1% single; moderate 5-8%, 3-5%, <=2%; growth 5-10%, 3-7%, <=3%.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import List, Optional

import numpy as np

QUESTIONS = [
    {"id": "drop", "text": "If your investments fell 20% in one year, you would...",
     "options": ["Sell everything", "Sell some", "Wait it out", "Wait, maybe buy a little", "Buy more"]},
    {"id": "goal", "text": "What matters most for this money?",
     "options": ["Not losing any of it", "Mostly safety, a little growth", "Balance safety and growth",
                 "Mostly growth", "Maximum growth"]},
    {"id": "loss", "text": "The largest one-year loss you could live with",
     "options": ["Under 5%", "5-10%", "10-20%", "20-30%", "Over 30%"]},
    {"id": "experience", "text": "Investing experience",
     "options": ["None", "A little", "Some", "Good", "Extensive"]},
    {"id": "income", "text": "Steady income or growth?",
     "options": ["Steady income only", "Mostly income", "Both equally", "Mostly growth", "Growth only"]},
]

# level, name, volatility band, equity range, (commodities, gold, single commodity) caps
PROFILES = [
    (1, "Conservative", (0.04, 0.08), (0.15, 0.35), (0.05, 0.05, 0.01)),
    (2, "Moderately conservative", (0.06, 0.10), (0.30, 0.50), (0.05, 0.05, 0.01)),
    (3, "Moderate", (0.08, 0.125), (0.45, 0.65), (0.08, 0.05, 0.02)),
    (4, "Moderately aggressive", (0.11, 0.15), (0.60, 0.80), (0.10, 0.07, 0.03)),
    (5, "Aggressive", (0.13, 0.18), (0.75, 0.95), (0.10, 0.07, 0.03)),
]


@dataclass
class RiskProfile:
    source: str  # "questionnaire" or "advisor"
    tolerance: Optional[int]
    capacity: Optional[int]
    level: Optional[int]
    name: str
    volatility_band: tuple
    equity_range: tuple
    caps: dict
    reasons: List[str]

    def to_dict(self) -> dict:
        return asdict(self)


def capacity_score(persona) -> tuple:
    """Risk capacity 1-5 from time to retirement and how much spending guaranteed income covers."""
    years = persona.retirement_age - persona.age
    score = 5 if years >= 15 else 4 if years >= 10 else 3 if years >= 5 else 2
    reasons = [f"{max(0, years)} years to retirement -> {score}"]
    guaranteed = persona.social_security_fra_benefit + (persona.db_pension.annual_benefit if persona.db_pension else 0)
    cover = guaranteed / persona.annual_spending_real if persona.annual_spending_real > 0 else 1.0
    if cover >= 0.75:
        score += 1
        reasons.append(f"guaranteed income covers {cover:.0%} of spending: +1")
    elif cover < 0.25:
        score -= 1
        reasons.append(f"guaranteed income covers only {cover:.0%} of spending: -1")
    else:
        reasons.append(f"guaranteed income covers {cover:.0%} of spending: no change")
    return max(1, min(5, score)), reasons


def tolerance_score(answers: List[int]) -> int:
    if len(answers) != len(QUESTIONS) or any(not 1 <= int(a) <= 5 for a in answers):
        raise ValueError(f"risk_answers needs {len(QUESTIONS)} answers, each 1-5.")
    return max(1, min(5, round(sum(answers) / len(answers))))


def apply_risk_profile(persona) -> RiskProfile:
    """Set the persona's hard limits from its risk answers (if given). Returns the profile for the trace."""
    if not persona.risk_answers:
        reasons = ["No questionnaire answers: limits entered directly."]
        if persona.equity_min <= 0.0 and persona.equity_max >= 1.0:
            # No questionnaire and no equity range set: an advisor would not accept anything from 0% to 100%
            # stocks; use the pension playbook's band for the client's age (the same band the evaluator warns
            # against). Without it the external benchmark put 60-year-olds at 13-17% equity.
            from tax import EQUITY_GUIDELINE, guideline
            persona.equity_min, persona.equity_max = guideline(EQUITY_GUIDELINE, persona.age)
            persona.equity_range_from_playbook = True  # step 1 default; capped by the volatility limit later
            reasons.append(f"No equity range given: the pension playbook's {persona.equity_min:.0%}-"
                           f"{persona.equity_max:.0%} for age {persona.age} is used.")
        return RiskProfile(
            source="advisor", tolerance=None, capacity=None, level=None, name="Advisor-set limits",
            volatility_band=(persona.min_volatility, persona.max_volatility),
            equity_range=(persona.equity_min, persona.equity_max),
            caps={"commodity": persona.max_commodity_weight, "gold": persona.max_gold_weight,
                  "single_commodity": persona.max_single_commodity_weight},
            reasons=reasons,
        )
    tol = tolerance_score(persona.risk_answers)
    cap, why = capacity_score(persona)
    level = min(tol, cap)
    _, name, band, eq, (c, g, s) = PROFILES[level - 1]
    persona.min_volatility, persona.max_volatility = band
    persona.risk_level = level
    persona.equity_min, persona.equity_max = eq
    persona.max_commodity_weight, persona.max_gold_weight, persona.max_single_commodity_weight = c, g, s
    reasons = [f"Willingness (questionnaire average): {tol}", "Ability: " + "; ".join(why) + f" = {cap}",
               f"Profile = lower of the two = {level} ({name})"]
    return RiskProfile(source="questionnaire", tolerance=tol, capacity=cap, level=level, name=name,
                       volatility_band=band, equity_range=eq,
                       caps={"commodity": c, "gold": g, "single_commodity": s}, reasons=reasons)


# Risk aversion by profile level: the earlier engine's anchors (conservative 5, moderate 3, aggressive 2), with the
# two in-between levels halfway. Without a level, by the volatility limit (data/assumptions.json).
CRRA_BY_LEVEL = {1: 5.0, 2: 4.0, 3: 3.0, 4: 2.5, 5: 2.0}
CRRA_BY_MAX_VOLATILITY = ((0.08, 5.0), (0.125, 3.0), (1.0, 2.0))
CRRA_BY_TOLERANCE = {"conservative": 5.0, "moderate": 3.0, "aggressive": 2.0}


def crra_for(persona) -> float:
    """Risk aversion for certainty-equivalent spending: the client's own value if set, else from the questionnaire's
    average answer (continuous, within the profile level +-0.5), else the stated risk profile level (1-5), else the stated tolerance, else the volatility limit (cautious 5, moderate 3,
    aggressive 2; from the team's earlier engine). Used by the evaluator, the ledger and the mean-CVaR optimizer."""
    g = getattr(persona, "crra_gamma", None)
    if g:
        return float(g)
    lv = getattr(persona, "risk_level", None)
    answers = getattr(persona, "risk_answers", None)
    if lv in CRRA_BY_LEVEL and answers and len(answers) == len(QUESTIONS):
        # the questionnaire's average as a continuous level (3.4 is not 3.0), kept within the profile's own level
        # (+-0.5) so the risk aversion never contradicts the limits; ability (capacity) still caps it
        cap, _ = capacity_score(persona)
        x = min(sum(answers) / len(answers), float(cap))
        x = min(max(x, lv - 0.5), lv + 0.5)
        levels = sorted(CRRA_BY_LEVEL)
        return float(np.interp(x, levels, [CRRA_BY_LEVEL[k] for k in levels]))
    if lv in CRRA_BY_LEVEL:
        return CRRA_BY_LEVEL[lv]
    tol = (getattr(persona, "risk_tolerance", None) or "").lower()
    if tol in CRRA_BY_TOLERANCE:
        return CRRA_BY_TOLERANCE[tol]
    for ceiling, gamma in CRRA_BY_MAX_VOLATILITY:
        if persona.max_volatility <= ceiling + 1e-12:
            return gamma
    return CRRA_BY_MAX_VOLATILITY[-1][1]


def public_tables() -> dict:
    return {"questions": QUESTIONS,
            "profiles": [{"level": l, "name": n, "volatility_band": b, "equity_range": e,
                          "caps": {"commodity": c[0], "gold": c[1], "single_commodity": c[2]}}
                         for l, n, b, e, c in PROFILES]}
