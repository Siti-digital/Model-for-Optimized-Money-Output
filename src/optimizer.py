"""Plan list (steps 3-4): candidate mixes x retirement choices, in one stage.

Mixes come from the constrained efficient frontier (frontier.py, the default) or, for comparison, from a
fixed-step grid over the core products plus a small menu of commodity sleeves. Every mix, and the client's
current holdings, is combined with every retirement choice that applies to the client:
  - Social Security claiming age (62, 67, 70)
  - DB pension as lifetime income or as the lump sum (rolled to the IRA)
  - Roth conversions: none, or up to the top of the 12% / 22% / 24% bracket, between retirement and RMD age; from
    age 63 they also stop below the first Medicare IRMAA threshold (income at 63 sets the premium at 65), unless the
    client turns that off (persona.conversion_irmaa_cap)
There is no ranking here: every plan goes to the engine and the evaluator.
"""
from __future__ import annotations

import itertools
import math
from typing import Dict, List, Optional, Any

from models import Candidate, Persona, Policy, Product

SS_CLAIM_AGES = (62, 67, 70)
CONVERSION_BRACKETS = (None, 0.12, 0.22, 0.24)
MAX_PLANS = 2000  # guard: refuse rather than run for minutes
CI_LABEL = "Current (CI)"

# Grid method only: commodity sleeves (gold, broad basket, single commodity) as share of the whole portfolio.
SLEEVES = [
    (0.00, 0.00, 0.00), (0.03, 0.00, 0.00), (0.05, 0.00, 0.00), (0.03, 0.03, 0.00),
    (0.04, 0.04, 0.00), (0.03, 0.03, 0.02), (0.05, 0.03, 0.02),
]


def _short(w: float) -> str:
    return f"{w * 100:.0f}"


def label_for(weights: Dict[str, float], order: List[str], glide: Optional[Dict[str, Any]] = None) -> str:
    base = " / ".join(f"{p} {_short(weights[p])}" for p in order if weights.get(p, 0) > 1e-9)
    if glide:
        end = " / ".join(f"{p} {_short(glide['end_weights'][p])}" for p in order
                         if glide["end_weights"].get(p, 0) > 1e-9)
        return f"Glide {base} -> {end} over {int(glide['years'])}y"
    return base


def base_policy(persona: Persona) -> Policy:
    """The client's current choices: own claiming ages, the pension's default form (joint and 50% survivor for a
    married client, as the law makes it), no conversions, the current withdrawal order."""
    married_db = persona.db_pension is not None and persona.spouse is not None
    return Policy(ss_claim_age=persona.ss_claim_age, db_election="joint_50" if married_db else "annuity",
                  roth_conversion_bracket=None, withdrawal=persona.withdrawal_strategy or "taxable_first",
                  spouse_ss_claim_age=persona.spouse.ss_claim_age if persona.spouse else None)


def withdrawal_options(persona: Persona, has_traditional: bool) -> List[str]:
    """Withdrawal strategies to test: all of them when they can differ (Traditional money plus money elsewhere),
    otherwise only the client's own. The Owl option needs the optimiser installed (src/owl_bridge.py)."""
    from withdrawals import STRATEGIES
    totals = persona.account_totals()
    other = totals["taxable"] + totals["roth"] > 0
    opts = ["taxable_first", "bracket_12", "bracket_22"] if (has_traditional and other) else ["taxable_first"]
    try:
        from owl_bridge import owl_available
        if has_traditional and other and owl_available():
            opts.append("owl")
    except ImportError:
        pass
    if persona.withdrawal_options:
        bad = [o for o in persona.withdrawal_options if o not in STRATEGIES]
        if bad:
            raise ValueError(f"Unknown withdrawal strategies: {bad}")
        opts = [o for o in opts if o in persona.withdrawal_options]
    base = persona.withdrawal_strategy or "taxable_first"
    return sorted(set(opts) | {base}, key=lambda o: (o != base, list(STRATEGIES).index(o)))


# ---------------------------------------------------------------- grid mixes (comparison method)

def _check_step(step: float) -> int:
    n = round(1 / step)
    if n < 1 or abs(1 / step - n) > 1e-6:
        raise ValueError(f"Step {step} must be 1 divided by a whole number, e.g. 0.1, 0.05, 0.02, 0.01.")
    return n


def _core_splits(core: List[str], step: float) -> List[Dict[str, float]]:
    if not core:
        return [{}]
    if len(core) == 1:
        return [{core[0]: 1.0}]
    n = _check_step(step)
    out = []
    for combo in itertools.product(range(n + 1), repeat=len(core) - 1):
        if sum(combo) > n:
            continue
        ws = [c / n for c in combo] + [(n - sum(combo)) / n]
        out.append(dict(zip(core, ws)))
    return out


def grid_size(n_core: int, step: float, n_sleeves: int) -> int:
    n = round(1 / step)
    return n_sleeves if n_core <= 1 else n_sleeves * math.comb(n + n_core - 1, n_core - 1)


def grid_mixes(products: Dict[str, Product], step: float = 0.1) -> List[Dict[str, float]]:
    order = list(products)
    open_ = [p for p in order if products[p].open_to_new_money]
    core = [p for p in open_ if not products[p].is_commodity]
    gold = [p for p in open_ if products[p].asset_class == "gold"]
    broad = [p for p in open_ if products[p].asset_class == "commodity" and not products[p].single_commodity]
    single = [p for p in open_ if products[p].asset_class == "commodity" and products[p].single_commodity]
    _check_step(step)
    sleeves = {((g if gold else 0.0), (b if broad else 0.0), (s if single else 0.0)) for g, b, s in SLEEVES}
    if grid_size(len(core), step, len(sleeves)) > MAX_PLANS:
        raise ValueError(f"A step of {step:g} with {len(core)} core products creates too many mixes. "
                         f"Use a larger step or the frontier method.")
    out, seen = [], set()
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
            if key not in seen:
                seen.add(key)
                out.append(w)
    return out


# ---------------------------------------------------------------- retirement choices and the plan list

def policy_options(persona: Persona, has_traditional: bool) -> Dict[str, list]:
    """The retirement choices that apply to this client.
    Social Security: the claiming ages (for a couple, pairs of ages) from the claiming optimiser
    (src/social_security.claiming_options: expected lifetime value with spousal and survivor rules), the best pairs
    plus the client's own. Pension: the annuity form with the highest expected value (ties: the legal default) and
    the lump sum if offered (src/pension.options_for_grid)."""
    from pension import options_for_grid
    db = persona.db_pension
    lump = bool(db and db.lump_sum > 0 and db.start_age > persona.age)
    can_choose = persona.social_security_fra_benefit > 0 and persona.age <= persona.ss_claim_age and persona.age < 70
    if can_choose:
        from social_security import claiming_options
        pairs = claiming_options(persona)["pairs"]
    else:
        pairs = [(persona.ss_claim_age, persona.spouse.ss_claim_age if persona.spouse else None)]
    conv = CONVERSION_BRACKETS if (has_traditional or lump) else (None,)
    db_opts = options_for_grid(persona)["elections"] if db else ["annuity"]
    return {"ss_claim_ages": sorted({a for a, _ in pairs}), "ss_claim_pairs": [list(p) for p in pairs],
            "db_elections": db_opts, "roth_conversion_brackets": list(conv),
            "withdrawal_strategies": withdrawal_options(persona, has_traditional)}


def policies(persona: Persona, has_traditional: bool) -> List[Policy]:
    o = policy_options(persona, has_traditional)
    out = [Policy(ss_claim_age=a, db_election=d, roth_conversion_bracket=c, withdrawal=w, spouse_ss_claim_age=b)
           for (a, b), d, c, w in itertools.product([tuple(x) for x in o["ss_claim_pairs"]], o["db_elections"],
                                                    o["roth_conversion_brackets"], o["withdrawal_strategies"])]
    base = base_policy(persona)
    if base not in out:  # the client's own choices always run (the current-portfolio plan uses them)
        out.append(base)
    out.sort(key=lambda p: p != base)  # the client's default choices first
    return out


def policy_tag(p: Policy) -> str:
    bits = [f"SS@{p.ss_claim_age}" + (f"/{p.spouse_ss_claim_age}" if p.spouse_ss_claim_age else "")]
    if p.db_election == "lump_sum":
        bits.append("lump sum")
    elif p.db_election in ("joint_50", "joint_100"):
        bits.append("pension J&S " + ("50%" if p.db_election == "joint_50" else "100%"))
    if p.roth_conversion_bracket:
        bits.append(f"Roth→{p.roth_conversion_bracket:.0%}")
    if p.withdrawal != "taxable_first":
        from withdrawals import STRATEGIES
        bits.append(f"WD {STRATEGIES[p.withdrawal]['short']}")
    if p.annuity_share:
        bits.append(f"annuity {p.annuity_share:.0%}")
    return ", ".join(bits)


def plan_list(persona: Persona, products: Dict[str, Product], mixes: List[Dict[str, float]],
              has_traditional: bool, glides: Optional[List[Optional[Dict[str, Any]]]] = None) -> List[Candidate]:
    """The current holdings and every mix, each with every retirement choice. The first plan is the CI as-is."""
    order = list(products)
    pols = policies(persona, has_traditional)
    total = (len(mixes) + 1) * len(pols)
    if total > MAX_PLANS:
        raise ValueError(f"{len(mixes) + 1} mixes x {len(pols)} retirement choices = {total:,} plans "
                         f"(limit {MAX_PLANS:,}). Use fewer mixes.")
    base = base_policy(persona)
    out: List[Candidate] = []
    ci = persona.current_weights()
    for pol in pols:
        label = CI_LABEL if pol == base else f"Current · {policy_tag(pol)}"
        out.append(Candidate(label, ci, pol, is_ci=True, mix=CI_LABEL))
    from location import account_targets
    glides = glides or [None] * len(mixes)
    for w, g in zip(mixes, glides):
        mix = label_for(w, order, g)
        aw = account_targets(w, persona, products)
        if g:
            g = {**g, "end_account_weights": account_targets(g["end_weights"], persona, products)}
        for pol in pols:
            out.append(Candidate(f"{mix} · {policy_tag(pol)}", dict(w), pol, mix=mix, account_weights=aw, glide=g))
    return out
