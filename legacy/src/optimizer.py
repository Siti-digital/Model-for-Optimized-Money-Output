"""Optimizer: generates candidate plans (PIs) in two stages.

Stage A (allocation): the core (non-commodity) products are split on a grid, then combined with a small
menu of commodity sleeves taken from the commodities playbook's allocation guidance (gold first, a broad
basket next, a single commodity last). Products closed to new money (e.g. a legacy annuity) are only
held or sold, never bought. The current portfolio (CI) is always a candidate.

Stage B (policy): for the best allocations from stage A, try the pension playbook's levers:
Social Security claiming age, DB lump sum vs annuity, and Roth conversions in the gap years before RMDs.
"""
from __future__ import annotations

import itertools
from typing import Dict, List

from models import Candidate, Persona, Policy, Product

# Commodity sleeves: (gold, broad basket, single commodity) as share of the whole portfolio.
SLEEVES = [
    (0.00, 0.00, 0.00),
    (0.03, 0.00, 0.00),
    (0.05, 0.00, 0.00),
    (0.03, 0.03, 0.00),
    (0.04, 0.04, 0.00),
    (0.03, 0.03, 0.02),
    (0.05, 0.03, 0.02),
]
SS_CLAIM_AGES = (62, 67, 70)
CONVERSION_BRACKETS = (None, 0.12, 0.22)


def _short(w: float) -> str:
    return f"{w * 100:.0f}"


def label_for(weights: Dict[str, float], order: List[str]) -> str:
    return " / ".join(f"{p} {_short(weights[p])}" for p in order if weights.get(p, 0) > 1e-9)


def base_policy(persona: Persona) -> Policy:
    return Policy(ss_claim_age=persona.ss_claim_age, db_election="annuity", roth_conversion_bracket=None)


def _core_splits(core: List[str], step: float) -> List[Dict[str, float]]:
    if not core:
        return [{}]
    if len(core) == 1:
        return [{core[0]: 1.0}]
    n = round(1 / step)
    out = []
    for combo in itertools.product(range(n + 1), repeat=len(core) - 1):
        if sum(combo) > n:
            continue
        ws = [c / n for c in combo] + [(n - sum(combo)) / n]
        out.append(dict(zip(core, ws)))
    return out


def stage_a(persona: Persona, products: Dict[str, Product], step: float = 0.1) -> List[Candidate]:
    order = list(products)
    open_ = [p for p in order if products[p].open_to_new_money]
    core = [p for p in open_ if not products[p].is_commodity]
    gold = [p for p in open_ if products[p].asset_class == "gold"]
    broad = [p for p in open_ if products[p].asset_class == "commodity" and not products[p].single_commodity]
    single = [p for p in open_ if products[p].asset_class == "commodity" and products[p].single_commodity]
    if len(core) > 2:
        step = max(step, 0.2)  # keep the grid small when the core has 3+ products

    sleeves = set()
    for g, b, s in SLEEVES:
        if (g and not gold) or (b and not broad) or (s and not single):
            # No product of that kind in the universe: drop that part of the sleeve.
            g, b, s = (g if gold else 0.0), (b if broad else 0.0), (s if single else 0.0)
        sleeves.add((g, b, s))

    ci = persona.current_weights()
    cands = [Candidate("Current (CI)", ci, base_policy(persona), is_ci=True)]
    seen = set()
    for g, b, s in sorted(sleeves):
        sleeve = {}
        if g:
            sleeve[gold[0]] = g
        if b:
            sleeve[broad[0]] = b
        if s:
            sleeve[single[0]] = s
        rest = 1.0 - (g + b + s)
        for split in _core_splits(core, step):
            w = {p: round(v * rest, 4) for p, v in split.items()}
            w.update(sleeve)
            w = {p: v for p, v in w.items() if v > 1e-9}
            key = tuple(sorted(w.items()))
            if key in seen:
                continue
            seen.add(key)
            cands.append(Candidate(label_for(w, order), w, base_policy(persona)))
    return cands


def stage_b(persona: Persona, bases: List[Candidate], has_traditional: bool) -> List[Candidate]:
    """Policy variants on top of the given allocations (the base policy itself is already evaluated)."""
    db = persona.db_pension
    elections = ["annuity", "lump_sum"] if (db and db.lump_sum > 0 and db.start_age > persona.age) else ["annuity"]
    claim_ages = SS_CLAIM_AGES if persona.social_security_fra_benefit > 0 and persona.age < 70 else (persona.ss_claim_age,)
    claim_ages = tuple(a for a in claim_ages if a >= persona.age) or (persona.ss_claim_age,)
    conversions = CONVERSION_BRACKETS if (has_traditional or "lump_sum" in elections) else (None,)

    out = []
    for base in bases:
        for ss, el, cv in itertools.product(claim_ages, elections, conversions):
            pol = Policy(ss_claim_age=ss, db_election=el, roth_conversion_bracket=cv)
            if pol == base.policy:
                continue
            name = "Current" if base.is_ci else base.label
            out.append(Candidate(
                f"{name} · {_policy_tag(pol)}", dict(base.weights), pol,
                is_ci=base.is_ci, stage="B", parent=base.label,
                account_weights=base.account_weights, advisory_fees=base.advisory_fees,
            ))
    return out


def _policy_tag(p: Policy) -> str:
    bits = [f"SS@{p.ss_claim_age}"]
    if p.db_election == "lump_sum":
        bits.append("lump sum")
    if p.roth_conversion_bracket:
        bits.append(f"Roth→{p.roth_conversion_bracket:.0%}")
    return ", ".join(bits)
