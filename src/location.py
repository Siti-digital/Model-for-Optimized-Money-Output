"""Asset location: turn a household target mix into account-level holdings.

Deterministic rule (standard asset-location practice):
  0. Holdings that cannot move stay where they are: annuitised contracts (vehicle "Income annuity"), products whose
     exit charge is 100%, and holdings marked `locked`. The target mix is applied to the MOVABLE money; locked
     holdings are reported on top (model mixes never contain them, so they cannot satisfy the target anyway).
  0b. STICKY: a holding the target still wants stays in its account (up to the target amount) when moving it would
     cost something: a taxable holding with an unrealised gain, a contract or fund with an exit / surrender charge,
     or a product that cannot be bought again (legacy funds, annuities). Moving it would mean selling it there and
     buying it elsewhere, realising the cost for nothing. Free-to-move money (tax-advantaged accounts, taxable
     holdings at or below basis) is placed by the steps below.
  1. Municipal bonds go to the taxable account (their interest is federally tax-exempt; inside a 401(k)/IRA/Roth the
     exemption is wasted). The tax-equivalent-yield test at the client's federal bracket is reported: if munis do not
     beat taxable bonds at this bracket, a warning says so (the household mix itself is not changed here).
  2. Tax-deferred accounts (401(k) and Traditional IRA, filled as one bucket, then split in proportion to their
     movable balances) take the tax-INEFFICIENT assets (tag "inefficient": taxable bonds, REITs, high-distribution
     and futures funds), highest estimated yearly tax drag first; a product splits across accounts if it does not fit.
  3. The Roth takes the highest expected-growth assets (after-fee expected return, highest first) from what is left.
  4. The taxable account takes the most tax-efficient of what is left (lowest drag: broad equity ETFs, munis).
  5. What is still left (neutral or efficient assets) fills the remaining tax-deferred room, least efficient first.
  6. Anything that still does not fit (e.g. munis with no taxable room) goes wherever room is left, with a note.
Household weights equal the target exactly (no rounding), so the +/-0.5% tolerance check is a guard.

Tax drag (yearly tax per $ held in a taxable account) is a ranking device with reference rates, documented here:
  bond: expected return x 24% (interest taxed as ordinary income yearly)
  ordinary_fund: expected return x 24% (gains paid out as ordinary dividends yearly)
  reit: dividend yield x 80% x 24% (ordinary dividends, 20% deductible under IRC 199A)
  sec1256: expected return x (60% x 15% + 40% x 24%) (marked to market yearly)
  collectible: expected return x 28% / 10 (no yearly tax; up to 28% on sale, assumed held ~10 years)
  equity: dividend yield x 15% (qualified), +0.4% x 24% for actively managed mutual funds (turnover proxy)
  muni: 0 (tax-exempt); annuity: 0 (already tax-deferred)
Tags: drag >= 0.6% "inefficient", >= 0.25% "neutral", else "efficient"; munis "tax_exempt"; a product's registry
field `tax_efficiency` overrides the derived tag.
"""
from __future__ import annotations

from typing import Any, Dict, Optional, List

from engine import client_rates
from models import Persona, Product

TRAD = ("trad_401k", "trad_ira")
ACCOUNTS = ("taxable", "trad_401k", "trad_ira", "roth")
REF_ORDINARY, REF_QUALIFIED, REF_COLLECTIBLE = 0.24, 0.15, 0.28
COLLECTIBLE_HOLD_YEARS = 10
ACTIVE_TURNOVER_DRAG = 0.004
INEFFICIENT_AT, NEUTRAL_AT = 0.006, 0.0025
TOLERANCE = 0.005
TAG_ORDER = {"inefficient": 3, "neutral": 2, "efficient": 1, "tax_exempt": 0, "deferred": 0}


def tax_profile(p: Product) -> Dict[str, Any]:
    """Estimated yearly tax drag (ranking only) and tax-efficiency tag for one product."""
    er, dy, tc = max(p.expected_return, 0.0), max(p.dividend_yield, 0.0), p.tax_class
    if tc == "muni":
        drag, why = 0.0, "federally tax-exempt interest"
    elif tc == "annuity":
        drag, why = 0.0, "already tax-deferred"
    elif tc == "bond":
        drag, why = er * REF_ORDINARY, "interest taxed as ordinary income every year"
    elif tc == "ordinary_fund":
        drag, why = er * REF_ORDINARY, "gains paid out as ordinary dividends every year"
    elif tc == "reit":
        drag, why = dy * 0.8 * REF_ORDINARY, "REIT dividends taxed as ordinary income (20% deductible)"
    elif tc == "sec1256":
        drag, why = er * (0.6 * REF_QUALIFIED + 0.4 * REF_ORDINARY), "futures marked to market every year (60/40)"
    elif tc == "collectible":
        drag, why = er * REF_COLLECTIBLE / COLLECTIBLE_HOLD_YEARS, "no yearly tax; up to 28% collectible rate on sale"
    else:  # equity
        drag, why = dy * REF_QUALIFIED, "qualified dividends; gains deferred until sold"
        if p.vehicle == "Mutual fund" and p.expense_ratio > 0.005:
            drag += ACTIVE_TURNOVER_DRAG * REF_ORDINARY
            why += "; active fund turnover"
    if tc == "muni":
        tag = "tax_exempt"
    elif tc == "annuity":
        tag = "deferred"
    else:
        tag = "inefficient" if drag >= INEFFICIENT_AT else "neutral" if drag >= NEUTRAL_AT else "efficient"
    if p.tax_efficiency:
        tag, why = p.tax_efficiency, why + " (registry tag)"
    return {"tag": tag, "drag": drag, "why": why}


def _buyable(p: Product) -> bool:
    from frontier import model_eligible
    return model_eligible(p)


def account_targets(weights: Dict[str, float], persona: Persona, products: Dict[str, Product]) -> Dict[str, Dict[str, float]]:
    """Per-account target weights (share of each account's whole balance, locked holdings included) for a household
    mix, from locate(). Used by the engine and the transition ledger so every account holds its own mix."""
    key = (id(persona), id(products), tuple(sorted((k, round(v, 12)) for k, v in weights.items())))
    hit = _AT_CACHE.get(key)
    if hit is not None:
        return hit
    prop = _proposal_accounts(weights, persona)
    if prop is not None:  # the client's own proposal, given per account: use it as written
        _AT_CACHE[key] = prop
        return prop
    loc = locate(weights, persona, products)
    out = {}
    for a in ACCOUNTS:
        acc = loc["accounts"][a]
        bal = acc["balance"]
        hold = dict(acc["holdings"])
        for k, x in acc["locked"].items():
            hold[k] = hold.get(k, 0.0) + x
        out[a] = {k: x / bal for k, x in hold.items() if bal > 0 and x > 1e-9}
    if len(_AT_CACHE) > 4096:
        _AT_CACHE.clear()
    _AT_CACHE[key] = out
    return out


_AT_CACHE: Dict[Any, Dict[str, Dict[str, float]]] = {}


def _proposal_accounts(weights: Dict[str, float], persona: Persona) -> Optional[Dict[str, Dict[str, float]]]:
    """persona.proposed_account_weights when `weights` is the persona's proposed household mix: the proposed accounts
    at their new mix, every other account as it is today."""
    aw = getattr(persona, "proposed_account_weights", None)
    pp = getattr(persona, "proposed_portfolio", None)
    if not aw or not pp:
        return None
    keys = {k for k, v in weights.items() if v > 1e-9}
    if keys != {k for k, v in pp.items() if v > 1e-9} or any(abs(weights[k] - pp[k]) > 1e-6 for k in keys):
        return None
    out = {}
    for a in ACCOUNTS:
        if a in aw:
            out[a] = dict(aw[a])
        else:
            out[a] = persona.account_mix(a)
    return out


def is_locked(h, products: Dict[str, Product]) -> bool:
    p = products.get(h.product_id)
    return bool(h.locked or (p and (p.vehicle == "Income annuity" or p.exit_charge >= 0.999)))


def muni_test(persona: Persona, products: Dict[str, Product], weights: Dict[str, float]) -> Dict[str, Any]:
    """Tax-equivalent yield of the munis in the mix at the client's federal bracket vs the core taxable bond fund."""
    munis = [k for k in weights if products[k].tax_class == "muni"]
    if not munis:
        return {"present": False}
    rate = client_rates(persona)["ordinary"]
    ref = products.get("BD") or next((p for p in products.values() if p.tax_class == "bond"), None)
    out = {"present": True, "federal_bracket": rate, "reference_bond": ref.id if ref else None, "funds": []}
    for k in munis:
        m = products[k]
        tey = (m.expected_return - m.expense_ratio) / (1 - rate) if rate < 1 else 0.0
        bond = (ref.expected_return - ref.expense_ratio) if ref else 0.0
        out["funds"].append({"id": k, "after_fee_return": m.expected_return - m.expense_ratio,
                             "tax_equivalent": tey, "taxable_bond": bond, "better": tey > bond})
    out["better"] = all(f["better"] for f in out["funds"])
    return out


def locate(weights: Dict[str, float], persona: Persona, products: Dict[str, Product]) -> Dict[str, Any]:
    """Account-level holdings ($) for a household target mix. See the module docstring for the rule."""
    totals = persona.account_totals()
    locked: Dict[str, Dict[str, float]] = {a: {} for a in ACCOUNTS}
    for h in persona.current_portfolio:
        if is_locked(h, products):
            locked[h.account][h.product_id] = locked[h.account].get(h.product_id, 0.0) + h.value
    room = {a: max(0.0, totals[a] - sum(locked[a].values())) for a in ACCOUNTS}
    movable = sum(room.values())
    w = {k: v for k, v in weights.items() if v > 0}
    tot_w = sum(w.values())
    left = {k: v / tot_w * movable for k, v in w.items()} if tot_w > 0 else {}
    prof = {k: tax_profile(products[k]) for k in w}
    growth = {k: products[k].expected_return - products[k].expense_ratio for k in w}

    trad_room = room["trad_401k"] + room["trad_ira"]
    bucket_room = {"taxable": room["taxable"], "trad": trad_room, "roth": room["roth"]}
    placed: Dict[str, Dict[str, float]] = {"taxable": {}, "trad": {}, "roth": {}}
    notes: List[str] = []
    steps: List[Dict[str, Any]] = []

    def put(bucket: str, k: str, step: str) -> None:
        x = min(left.get(k, 0.0), bucket_room[bucket])
        if x <= 1e-9:
            return
        placed[bucket][k] = placed[bucket].get(k, 0.0) + x
        bucket_room[bucket] -= x
        left[k] -= x
        steps.append({"step": step, "product": k, "account": bucket, "amount": x})

    # 0b sticky: keep costly-to-move holdings where they are, up to what the target still needs there
    sticky: Dict[str, Dict[str, float]] = {a: {} for a in ACCOUNTS}
    for h in sorted(persona.current_portfolio, key=lambda h: -(h.value - h.cost_basis)):
        k = h.product_id
        if k not in w or is_locked(h, products) or left.get(k, 0.0) <= 1e-9:
            continue
        prod = products[k]
        costly = ((h.account == "taxable" and h.value > h.cost_basis + 1e-6) or prod.exit_charge > 0
                  or bool(prod.surrender_schedule) or not _buyable(prod))
        if not costly:
            continue
        x = min(left[k], h.value, room[h.account] - sum(sticky[h.account].values()))
        if x <= 1e-9:
            continue
        sticky[h.account][k] = sticky[h.account].get(k, 0.0) + x
        left[k] -= x
        steps.append({"step": "0b kept in place (moving it would cost tax or charges)", "product": k,
                      "account": h.account, "amount": x})
    for a in ACCOUNTS:
        used = sum(sticky[a].values())
        if a == "taxable":
            bucket_room["taxable"] -= used
        elif a == "roth":
            bucket_room["roth"] -= used
        else:
            bucket_room["trad"] -= used
    trad_free = {a: room[a] - sum(sticky[a].values()) for a in TRAD}

    munis = sorted((k for k in w if products[k].tax_class == "muni"), key=lambda k: (-left[k], k))
    for k in munis:  # 1
        put("taxable", k, "1 munis to taxable")
    by_drag = sorted((k for k in w if products[k].tax_class != "muni"),
                     key=lambda k: (-prof[k]["drag"], -TAG_ORDER.get(prof[k]["tag"], 0), k))
    for k in by_drag:  # 2: only tax-inefficient assets go to the tax-deferred accounts first
        if prof[k]["tag"] == "inefficient":
            put("trad", k, "2 tax-inefficient to 401(k)/IRA")
    for k in sorted((k for k in w if products[k].tax_class != "muni"), key=lambda k: (-growth[k], k)):  # 3
        put("roth", k, "3 highest growth to Roth")
    for k in sorted(w, key=lambda k: (prof[k]["drag"], k)):  # 4
        put("taxable", k, "4 tax-efficient to taxable")
    for k in by_drag:  # 5: what is left (neutral / efficient) fills the tax-deferred room, least efficient first
        put("trad", k, "5 remaining to 401(k)/IRA")
    for k in sorted(w):  # 6
        for b in ("taxable", "roth", "trad"):
            if left[k] > 1e-6:
                if b != "taxable" and products[k].tax_class == "muni":
                    notes.append(f"{k}: no taxable room left, so some munis sit in a tax-advantaged account "
                                 f"(their tax exemption is wasted there)")
                put(b, k, "6 overflow")

    # Split the tax-deferred bucket between 401(k) and IRA in proportion to their movable balances.
    out: Dict[str, Dict[str, float]] = {"taxable": dict(placed["taxable"]), "roth": dict(placed["roth"]),
                                        "trad_401k": {}, "trad_ira": {}}
    free_total = sum(trad_free.values())
    for k, x in placed["trad"].items():
        for a in TRAD:
            share = trad_free[a] / free_total if free_total > 0 else 0.0
            if share > 0:
                out[a][k] = x * share
    for a in ACCOUNTS:  # add the sticky holdings back to their own accounts
        for k, x in sticky[a].items():
            out[a][k] = out[a].get(k, 0.0) + x

    achieved = {}
    for a in ACCOUNTS:
        for k, x in out[a].items():
            achieved[k] = achieved.get(k, 0.0) + x
    hh = {k: (achieved.get(k, 0.0) / movable if movable > 0 else 0.0) for k in set(w) | set(achieved)}
    target = {k: v / tot_w for k, v in w.items()} if tot_w > 0 else {}
    dev = max((abs(hh.get(k, 0.0) - target.get(k, 0.0)) for k in set(hh) | set(target)), default=0.0)

    mt = muni_test(persona, products, w)
    if mt.get("present") and not mt["better"]:
        worse = ", ".join(f["id"] for f in mt["funds"] if not f["better"])
        notes.append(f"Munis ({worse}) do not beat taxable bonds at the client's {mt['federal_bracket']:.0%} "
                     f"federal bracket (tax-equivalent return below {mt['reference_bond']}); consider the taxable "
                     f"bond instead.")
    if any(locked[a] for a in ACCOUNTS):
        notes.append("Locked holdings stay where they are; the target mix is applied to the movable money only.")

    accounts = {}
    for a in ACCOUNTS:
        hold = {k: x for k, x in out[a].items() if x > 1e-6}
        accounts[a] = {"balance": totals[a], "movable": room[a], "locked": locked[a], "holdings": hold,
                       "weights": {k: x / room[a] for k, x in hold.items()} if room[a] > 0 else {}}
    return {
        "accounts": accounts,
        "household": hh,
        "target": target,
        "max_deviation": dev,
        "within_tolerance": dev <= TOLERANCE,
        "movable_total": movable,
        "locked_total": sum(sum(v.values()) for v in locked.values()),
        "tags": prof,
        "muni_test": mt,
        "steps": steps,
        "notes": notes,
    }
