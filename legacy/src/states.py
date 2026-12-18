"""State tax treatment of retirement income and investment gains, tax year 2026.

Sources: finance research team playbooks (Nov 2026):
- "US Pension Funds": 50-state treatment of Social Security, pensions and 401(k)/IRA income
  (Income Lab, Jan 2026 rules; ustax.tools on Social Security).
- "Top 10 Traded Commodities": states that tax long-term gains below ordinary rates
  (Tax Foundation 2026) and California's extra early-withdrawal penalty.

Modelling simplifications (the playbook gives treatment, not full rate schedules):
- Each state's ordinary income tax is a single flat effective rate the advisor enters on the persona.
- `ltcg_factor` scales that rate for long-term gains (ratio of the state's top LTCG rate to its top
  ordinary rate, or the excluded share).
- The DB pension is assumed to be a private-sector pension, so "government pensions exempt" rules do not
  apply to it.
- Where the playbook says "partial exclusion" without an amount, the income is treated as taxed
  (conservative) and the note says so.
"""
from __future__ import annotations

from typing import Any, Dict

import numpy as np

EXEMPT = {"type": "exempt"}
TAXED = {"type": "taxed"}


def X(amount, min_age: int = 0, per_person: bool = False) -> Dict[str, Any]:
    """Exclusion of `amount` of this income type from state tax, from `min_age`."""
    return {"type": "exclusion", "amount": amount, "min_age": min_age, "per_person": per_person}


def S(code, name, ss=EXEMPT, pension=TAXED, ira=TAXED, shared=False, ltcg_factor=1.0, note="", **kw):
    return code, {"name": name, "income_tax": True, "ss": ss, "pension": pension, "ira": ira,
                  "shared_exclusion": shared, "ltcg_factor": ltcg_factor, "ltcg_extra": kw.get("ltcg_extra"),
                  "early_extra": kw.get("early_extra", 0.0), "note": note}


def NONE(code, name, note="No state income tax."):
    c, d = S(code, name, EXEMPT, EXEMPT, EXEMPT, note=note)
    d["income_tax"] = False
    return c, d


STATES: Dict[str, Dict[str, Any]] = dict([
    S("AL", "Alabama", pension=EXEMPT, note="DB pensions exempt; 401(k)/IRA partial exclusion at 65+ (amount not in playbook, treated as taxed)."),
    NONE("AK", "Alaska"),
    S("AZ", "Arizona", ltcg_factor=0.75, note="25% of net long-term gains excluded."),
    S("AR", "Arkansas", ltcg_factor=0.50, note="Small pension exclusion (not modelled); 50% of long-term gains excluded."),
    S("CA", "California", early_extra=0.025, note="Retirement income taxed; extra 2.5% state penalty on early withdrawals."),
    S("CO", "Colorado", ss={"type": "age", "full_age": 65, "partial_age": 55, "partial_amount": 20_000},
      pension=X(np.inf, 65), ira=X(np.inf, 65),
      note="65+ subtract all taxable Social Security and retirement income (caps removed 2026); 55-64 up to $20,000 of benefits."),
    S("CT", "Connecticut", ss={"type": "agi_exempt", "single": 75_000, "married_joint": 100_000, "above_share": 0.25},
      note="Social Security exempt under $75k/$100k AGI, else up to 25% taxable."),
    S("DE", "Delaware", pension=X(12_500, 60), ira=X(12_500, 60), shared=True, note="$12,500 exclusion at 60+."),
    NONE("FL", "Florida"),
    S("GA", "Georgia", pension=X(65_000, 62, True), ira=X(65_000, 62, True), shared=True,
      note="$65,000 retirement exclusion per person at 62+."),
    S("HI", "Hawaii", pension=EXEMPT, ltcg_factor=7.25 / 11, note="Employer-funded pensions exempt; IRA taxed; separate 7.25% capital-gains rate."),
    S("ID", "Idaho"),
    S("IL", "Illinois", pension=EXEMPT, ira=EXEMPT, note="All retirement income exempt."),
    S("IN", "Indiana"),
    S("IA", "Iowa", pension=X(np.inf, 55), ira=X(np.inf, 55), note="Retirement income exempt at 55+."),
    S("KS", "Kansas", note="Government pensions exempt; private pensions and IRA taxed."),
    S("KY", "Kentucky", pension=X(31_110), ira=X(31_110), shared=True, note="$31,110 retirement exclusion."),
    S("LA", "Louisiana", note="Government pensions exempt; private pensions and IRA taxed."),
    S("ME", "Maine", pension=X(25_000), note="$25,000 pension deduction; IRA taxed."),
    S("MD", "Maryland", pension=X(39_500, 65), note="$39,500 pension exclusion at 65+; IRA taxed; 2% surtax on income above $350k (not modelled)."),
    S("MA", "Massachusetts", note="Government pensions exempt; private pensions and IRA taxed."),
    S("MI", "Michigan", pension=X({"single": 65_987, "married_joint": 131_794}), ira=X({"single": 65_987, "married_joint": 131_794}),
      shared=True, note="Retirement deduction ~$65,987 single / ~$131,794 joint (phase-in complete 2026)."),
    S("MN", "Minnesota", ss={"type": "agi_exempt", "single": 84_490, "married_joint": 108_320},
      note="Social Security subtraction phases out above ~$84,490 / $108,320 (modelled as a cliff)."),
    S("MS", "Mississippi", pension=EXEMPT, ira=EXEMPT, note="All retirement income exempt."),
    S("MO", "Missouri", ltcg_factor=0.0, note="Partial pension exclusion (not modelled); capital gains exempt since 2025."),
    S("MT", "Montana", ss=TAXED, ltcg_factor=4.1 / 5.7, note="Social Security partly taxed (federal amount used); separate capital-gains rate."),
    S("NE", "Nebraska"),
    NONE("NV", "Nevada"),
    NONE("NH", "New Hampshire"),
    S("NJ", "New Jersey", pension=X(100_000, 62), ira=X(100_000, 62), shared=True, note="Up to $100,000 exclusion at 62+ (income-tested, test not modelled)."),
    S("NM", "New Mexico", ss={"type": "agi_exempt", "single": 100_000, "married_joint": 150_000},
      note="Social Security exempt under $100k/$150k AGI."),
    S("NY", "New York", pension=X(20_000, 60), ira=X(20_000, 60), shared=True,
      note="Private pension and IRA share a $20,000 exclusion at 59 1/2+."),
    S("NC", "North Carolina"),
    S("ND", "North Dakota", ltcg_factor=0.60, note="40% of long-term gains excluded."),
    S("OH", "Ohio"),
    S("OK", "Oklahoma", pension=X(10_000), ira=X(10_000), shared=True, note="$10,000 retirement exclusion."),
    S("OR", "Oregon"),
    S("PA", "Pennsylvania", pension=EXEMPT, ira=X(np.inf, 60), note="Retirement income exempt (IRA after 59 1/2)."),
    S("RI", "Rhode Island", ss={"type": "agi_exempt", "single": 107_000, "married_joint": 133_750, "min_age": 67},
      note="Social Security exempt at full retirement age under $107k/$133,750 AGI; pension modification not modelled."),
    S("SC", "South Carolina", pension=X(10_000), ira=X(10_000), shared=True, ltcg_factor=0.56, note="$10,000 retirement deduction; 44% of gains excluded."),
    NONE("SD", "South Dakota"),
    NONE("TN", "Tennessee"),
    NONE("TX", "Texas"),
    S("UT", "Utah", ss={"type": "agi_exempt", "single": 54_000, "married_joint": 90_000},
      note="Social Security taxed with a credit that phases out above $54k/$90k (modelled as exempt below)."),
    S("VT", "Vermont", ss={"type": "agi_exempt", "single": 55_000, "married_joint": 70_000}, note="Social Security exempt under $55k/$70k AGI."),
    S("VA", "Virginia", pension=X(12_000, 65), ira=X(12_000, 65), shared=True, note="$12,000 age deduction at 65+ (income test not modelled)."),
    NONE("WA", "Washington", note="No wage tax; 7% tax on long-term gains above $250,000 (does not reach retirement accounts)."),
    S("WV", "West Virginia", note="Social Security fully exempt from 2026; private pensions and IRA taxed."),
    S("WI", "Wisconsin", ltcg_factor=0.70, note="30% long-term gains deduction."),
    NONE("WY", "Wyoming"),
    S("DC", "District of Columbia"),
])
STATES["WA"]["ltcg_extra"] = {"rate": 0.07, "deduction": 250_000}


def _exclusion(rule, age: int, status: str) -> float:
    if rule["type"] == "exempt":
        return np.inf
    if rule["type"] == "taxed" or age < rule.get("min_age", 0):
        return 0.0
    amt = rule["amount"]
    if isinstance(amt, dict):
        amt = amt[status]
    if rule.get("per_person") and status == "married_joint":
        amt *= 2
    return amt


def state_tax(code: str, rate: float, age: int, status: str, *, other_ordinary, pension, ira_dist,
              ss_federal_taxable, ss, agi, ltcg):
    """State income tax for one year (vectorised over paths). Retirement-plan pieces are kept apart
    because each state treats them differently."""
    st = STATES[code]
    out = np.zeros_like(np.asarray(agi, dtype=float))
    lx = st.get("ltcg_extra")
    if lx:
        out = out + lx["rate"] * np.maximum(0.0, ltcg - lx["deduction"])
    if not st["income_tax"] or rate <= 0:
        return out

    pex, iex = _exclusion(st["pension"], age, status), _exclusion(st["ira"], age, status)
    if st["shared_exclusion"] and np.isfinite(pex):
        total = pension + ira_dist
        taxable_ret = np.maximum(0.0, total - pex)
    else:
        taxable_ret = np.maximum(0.0, pension - pex) + np.maximum(0.0, ira_dist - iex)

    r = st["ss"]
    if r["type"] == "exempt":
        ss_tax = 0.0
    elif r["type"] == "taxed":
        ss_tax = ss_federal_taxable
    elif r["type"] == "age":
        if age >= r["full_age"]:
            ss_tax = 0.0
        elif age >= r["partial_age"]:
            ss_tax = np.maximum(0.0, ss_federal_taxable - r["partial_amount"])
        else:
            ss_tax = ss_federal_taxable
    else:  # agi_exempt
        exempt = (agi < r[status]) & (age >= r.get("min_age", 0))
        above = np.minimum(ss_federal_taxable, r["above_share"] * ss) if "above_share" in r else ss_federal_taxable
        ss_tax = np.where(exempt, 0.0, above)

    base = other_ordinary + taxable_ret + ss_tax + st["ltcg_factor"] * ltcg
    return out + rate * np.maximum(0.0, base)


def public_table():
    """JSON-safe list for the UI."""
    def clean(rule):
        if rule["type"] != "exclusion":
            return rule
        amt = rule["amount"]
        if isinstance(amt, float) and np.isinf(amt):
            amt = "all"
        return {**rule, "amount": amt}

    return [
        {"code": c, "name": s["name"], "income_tax": s["income_tax"], "ss": s["ss"]["type"],
         "pension": clean(s["pension"]), "ira": clean(s["ira"]), "early_extra": s["early_extra"],
         "ltcg_factor": s["ltcg_factor"], "note": s["note"]}
        for c, s in sorted(STATES.items(), key=lambda kv: kv[1]["name"])
    ]
