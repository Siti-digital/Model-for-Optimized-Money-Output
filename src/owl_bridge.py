"""Bridge to the Owl retirement planner (owlplanner on PyPI, https://github.com/mdlacasse/Owl).

Owl solves a deterministic linear program for the optimal withdrawal (and Roth-conversion) schedule. We build one
Owl case from the persona and read back how much of the Traditional (401(k) + IRA) balance it draws each year; the
engine's "owl" withdrawal strategy follows that schedule (src/withdrawals.py).

Mapping of the persona into Owl (all amounts in nominal dollars; Owl's plan year 0 is the current calendar year,
which is also our simulation year 0, so ages line up one to one):
  individuals    married_joint -> two, otherwise one. Same age as the client; birth year = this year - age;
                 life expectancy = horizon_age. A couple's balances, income and benefits are split evenly.
  balances       persona.account_totals(): taxable, tax-deferred = 401(k) + IRA, tax-free = Roth.
                 Taxable cost basis from the holdings (so gains are taxed on withdrawal).
  wages          annual_income grows with inflation until retirement_age; the 401(k) deferral and employer match
                 follow the engine (deferral capped at the legal limit, Roth catch-up above the wage threshold).
  Social Security  social_security_fra_benefit (annual, today's dollars) as the monthly PIA, claimed at ss_claim_age
                 (the client's base claim age; the evaluator's other claim ages are not re-solved).
  DB pension     annual_benefit / 12 per month from start_age, indexed only if cola (annuity election; a lump sum
                 is not modelled here).
  spending       annual_spending_real, flat spending profile, in today's dollars (Owl's "netSpending").
  returns        one constant nominal return for every asset class = sum(weights x (expected_return -
                 expense_ratio)) of the CURRENT portfolio; inflation = persona.inflation.
  taxes          Owl's own federal brackets, standard deduction, RMD table and Medicare model. State tax is not
                 modelled (Owl has its own state tables; the persona's flat state rate is not passed).
  heirs          heir_tax_rate on the tax-deferred bequest.
Objective: "maxBequest" with the spending held fixed at annual_spending_real.
Roth conversions: the engine treats conversions as a separate lever, so the Owl case is solved with
maxRothConversion = 0 (conversions switched off); the withdrawals Owl reports are then withdrawals only.

Schedule: for simulated year t, share_t = (Owl's tax-deferred withdrawals - RMD) / (tax-deferred balance at the
start of the year - RMD), clipped to [0, 1]; zero before retirement. The RMD is Owl's own (its distribution-period
table times the start-of-year balance). Owl pays RMDs and then draws more only where that lowers lifetime tax or
raises the bequest, so the share is the voluntary part above the RMD.

owlplanner is imported lazily: the app starts without it, and owl_available() is False if it is missing or a smoke
solve fails.
"""
from __future__ import annotations

import datetime as _dt
import io
import logging
import threading
from typing import Dict, Optional

import numpy as np

from models import Persona
from tax import BASE_YEAR, DEFERRAL_LIMIT, ROTH_CATCHUP_WAGE_THRESHOLD, TOTAL_DC_LIMIT, deferral_limit

_AVAILABLE: Optional[bool] = None
_LOCK = threading.Lock()


def _import_owl():
    import owlplanner as owl  # noqa: PLC0415 (lazy on purpose)
    return owl


def _quiet(plan) -> None:
    """Silence Owl's own logging (loguru / stdlib) so a solve prints nothing."""
    try:
        plan.setVerbose(False)
    except Exception:  # noqa: BLE001
        pass
    try:
        from loguru import logger  # noqa: PLC0415
        logger.disable("owlplanner")
    except Exception:  # noqa: BLE001
        pass
    for name in ("owlplanner", "owl"):
        logging.getLogger(name).setLevel(logging.ERROR)


def _portfolio_return(persona: Persona, products: Dict[str, object]) -> float:
    """Expected nominal return after fees of the current portfolio (sum of weights x (return - expense ratio))."""
    r = 0.0
    for pid, w in persona.current_weights().items():
        p = products.get(pid) if hasattr(products, "get") else None
        if p is None:
            raise RuntimeError(f"Owl bridge: product {pid!r} of the current portfolio is not in the products")
        r += w * (p.expected_return - p.expense_ratio)
    return r


def _solve_case(persona: Persona, net_return: float):
    """Build and solve the Owl case. Returns the solved Plan."""
    owl = _import_owl()
    import pandas as pd  # noqa: PLC0415  (a dependency of owlplanner)

    this_year = _dt.date.today().year
    couple = persona.filing_status == "married_joint"
    n_i = 2 if couple else 1
    names = ["Client", "Spouse"][:n_i]
    yob = this_year - persona.age
    dobs = [f"{yob}-01-01"] * n_i
    horizon = int(persona.horizon_age)
    inf = float(persona.inflation)

    plan = owl.Plan(names, dobs, [horizon] * n_i, "pipeline-owl", verbose=False, logstreams=[io.StringIO()])
    _quiet(plan)

    totals = persona.account_totals()
    split = lambda v: [float(v) / n_i] * n_i  # noqa: E731
    plan.setAccountBalances(taxable=split(totals["taxable"]), taxDeferred=split(totals["trad_401k"] + totals["trad_ira"]),
                            taxFree=split(totals["roth"]), startDate="01-01", units="1")
    basis = sum(h.cost_basis for h in persona.current_portfolio if h.account == "taxable")
    if totals["taxable"] > 0:
        try:
            plan.setCostBasis(split(min(basis, totals["taxable"])), units="1")
        except Exception:  # noqa: BLE001 - optional refinement
            pass

    plan.setSpendingProfile("flat")
    plan.setHeirsTaxRate(100.0 * float(persona.heir_tax_rate))
    plan.setRates("user", values=[100 * net_return] * 3 + [100 * inf])
    plan.setAllocationRatios("individual", generic=[[[100, 0, 0, 0], [100, 0, 0, 0]]] * n_i)

    # Social Security: monthly PIA (today's dollars), claimed at the client's base claim age.
    pia = int(round(persona.social_security_fra_benefit / 12.0 / n_i))
    plan.setSocialSecurity([pia] * n_i, [float(persona.ss_claim_age)] * n_i)

    db = persona.db_pension
    if db and db.annual_benefit > 0:
        plan.setPension([int(round(db.annual_benefit / 12.0 / n_i))] * n_i, [float(db.start_age)] * n_i,
                        indexed=[bool(db.cola)] * n_i)

    # Wages and contributions while working (nominal, growing with inflation).
    tl = plan.zeroWagesAndContributions()
    for iname in names:
        df = tl[iname]
        for col in df.columns:  # float columns, so fractional dollars fit (flags and the year stay as they are)
            if col != "year" and df[col].dtype != bool:
                df[col] = df[col].astype(float)
        years = df["year"].to_numpy()
        for k, yr in enumerate(years):
            t = int(yr) - this_year
            age = persona.age + t
            if t < 0 or age >= persona.retirement_age:
                continue
            g = (1 + inf) ** t
            d = min(persona.annual_401k_contribution, deferral_limit(age))
            roth_def = max(0.0, d - DEFERRAL_LIMIT) if persona.annual_income > ROTH_CATCHUP_WAGE_THRESHOLD else 0.0
            pretax = d - roth_def
            match = max(0.0, min(persona.employer_match, TOTAL_DC_LIMIT - d))
            df.loc[df.index[k], "anticipated wages"] = (persona.annual_income - pretax) * g / n_i
            df.loc[df.index[k], "401k ctrb"] = pretax * g / n_i
            df.loc[df.index[k], "employer ctrb"] = match * g / n_i
            df.loc[df.index[k], "months worked"] = 12
            if roth_def > 0:
                df.loc[df.index[k], "Roth 401k ctrb"] = roth_def * g / n_i
                df.loc[df.index[k], "big-ticket items"] = -roth_def * g / n_i
        tl[iname] = df
    plan.setContributions(tl)

    plan.solve("maxBequest", options={"netSpending": float(persona.annual_spending_real), "units": "1",
                                      "maxRothConversion": 0})
    if getattr(plan, "caseStatus", "") != "solved":
        raise RuntimeError(f"Owl did not solve the case (status {getattr(plan, 'caseStatus', '?')!r}: "
                           f"{getattr(plan, 'solverMessage', '')})")
    return plan


def _smoke_ok() -> bool:
    """A tiny single-person case, solved once, to prove the library and an LP solver work."""
    owl = _import_owl()
    yob = _dt.date.today().year - 65
    plan = owl.Plan(["A"], [f"{yob}-01-01"], [75], "smoke", verbose=False, logstreams=[io.StringIO()])
    _quiet(plan)
    plan.setAccountBalances(taxable=[100.0], taxDeferred=[300.0], taxFree=[50.0], startDate="01-01", units="k")
    plan.setSpendingProfile("flat")
    plan.setRates("user", values=[5.0, 5.0, 5.0, 2.5])
    plan.setAllocationRatios("individual", generic=[[[100, 0, 0, 0], [100, 0, 0, 0]]])
    plan.solve("maxBequest", options={"netSpending": 30.0, "units": "k", "maxRothConversion": 0})
    return getattr(plan, "caseStatus", "") == "solved"


def owl_available() -> bool:
    """True only if owlplanner imports and a quick smoke solve works. Cached; never raises."""
    global _AVAILABLE
    if _AVAILABLE is not None:
        return _AVAILABLE
    with _LOCK:
        if _AVAILABLE is None:
            try:
                _AVAILABLE = bool(_smoke_ok())
            except BaseException as e:  # noqa: BLE001 - including SystemExit from a solver; must never raise
                if isinstance(e, KeyboardInterrupt):
                    raise
                _AVAILABLE = False
    return _AVAILABLE


def trad_schedule(persona: Persona, products: Dict[str, object]) -> np.ndarray:
    """Per simulated year (age = persona.age + t, t < horizon_age - age): the share (0..1) of the Traditional balance
    net of the RMD that Owl's optimal plan withdraws for spending. Zero before retirement. Deterministic."""
    years = int(persona.horizon_age - persona.age)
    try:
        net_return = _portfolio_return(persona, products)
        plan = _solve_case(persona, net_return)
        w = np.asarray(plan.w_ijn)  # (individual, account, year); account 1 = tax-deferred
        b = np.asarray(plan.b_ijn)
        rho = np.asarray(plan.rho_in)
        n_n = min(years, w.shape[2])
        out = np.zeros(years)
        for t in range(n_n):
            if persona.age + t < persona.retirement_age:
                continue
            bal = float(np.sum(b[:, 1, t]))
            rmd = float(np.sum(rho[:, t] * b[:, 1, t]))
            room = bal - rmd
            if room <= 1e-6:
                continue
            extra = float(np.sum(w[:, 1, t])) - rmd
            out[t] = min(1.0, max(0.0, extra / room))
        return out
    except RuntimeError:
        raise
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(f"Owl bridge failed to produce a withdrawal schedule: {e}") from e
