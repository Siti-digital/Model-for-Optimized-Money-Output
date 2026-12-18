"""Shared helpers for the external_v2 benchmark build.

Each family module (cases_*.py) defines CASES: a list of dicts made with case(). build.py turns them into
clients.jsonl / recommendations.jsonl / source_registry.csv / products_needed.csv.

Conventions (same as data/benchmark/external/_work/engine_cis.py):
- engine_ci is a persona dict in the earlier persona-file format read by src/personas.py convert()
  (fields of src/models.py Persona; holdings {product_id, value, cost_basis, account}; accounts taxable /
  trad_401k / trad_ira / roth; an 'options' block with risk_tolerance, liquidity_need_months, withdrawal_rule,
  assumptions).
- Risk limits are never in a source: max_volatility 0.12 and min_success_probability 0.85 are the engine's
  reference-persona defaults, always recorded as assumption A-risk.
"""
from __future__ import annotations

RETRIEVED = "2026-12-04"
DEF_RISK = {"max_volatility": 0.12, "min_success_probability": 0.85}
A_RISK = ("A-risk", "max_volatility 12%, min success probability 85%, risk_tolerance 'moderate'",
          "Source gives no risk limits for the engine; these are the engine's own reference-persona defaults "
          "(data/personas/reference_2_3.json), as in the previous round")
A_LAW = ("A-law", "Engine applies current (2026) US tax law, Medicare/IRMAA and RMD rules to as-published dollar inputs",
         "The engine has no historical-law mode; differences are disclosed, not corrected")
A_STATE = ("A-state", "State = TX (no state income tax), state_tax_rate 0",
           "Source names no state; a no-tax state removes a state-tax effect rather than adding one")
A_HORIZON = ("A-horizon", "horizon_age 95", "Source gives no planning horizon; 95 is a common planner default")
A_INFL = ("A-infl", "inflation 2.5%", "Source gives no inflation assumption")
A_HEIR = ("A-heir", "heir_tax_rate 0.22 (engine default)", "Source gives no heirs' tax rate")
A_BASIS = ("A-basis", "taxable cost basis = market value", "Source gives no cost basis; zero embedded gain is the neutral choice")


def acct(pid, value, account, basis=None):
    return {"product_id": pid, "value": float(value),
            "cost_basis": float(value if basis is None else basis), "account": account}


def eci(name, age, retire, spend, holdings, *, horizon=95, infl=0.025, filing="single", state="TX", srate=0.0,
        income=0.0, k401=0.0, match=0.0, ss=0.0, ss_age=67, spouse=None, db=None, heir=0.22, risk="moderate",
        liq=12, rule="constant_real", assumptions=(), cid=None, **extra):
    d = dict(name=name, age=int(age), retirement_age=int(retire), horizon_age=int(horizon),
             annual_spending_real=float(spend), inflation=infl, filing_status=filing, state=state,
             state_tax_rate=srate, annual_income=float(income), annual_401k_contribution=float(k401),
             employer_match=float(match), social_security_fra_benefit=float(ss), ss_claim_age=int(ss_age),
             heir_tax_rate=heir, **DEF_RISK, current_portfolio=list(holdings))
    if spouse:
        d["spouse"] = spouse
    if db:
        d["db_pension"] = db
    d.update(extra)
    d["options"] = {"risk_tolerance": risk, "liquidity_need_months": liq, "withdrawal_rule": rule,
                    "assumptions": [a[1] for a in assumptions]}
    d["id"] = cid
    d["products_file"] = None
    return d


def case(cid, src, *, family, ctype, jur, date, title, url, facts, pi, missing=(), ci=None, ci_reason=None,
         assumptions=(), completeness="partial", stages=None, planner="", publisher="", access="open",
         licence="", tax_year=None, pmap=(), notes=""):
    """pmap: list of (name, role 'ci'|'pi', product_id or None, asset_class, proposed_fund or '')."""
    if ci is not None:
        ci["id"] = cid
        ci["options"]["assumptions"] = [a[1] for a in assumptions]
    return dict(case_id=cid, source_id=src, family=family, case_type=ctype, jurisdiction=jur, as_of_date=date,
                tax_year=tax_year or (int(date[:4]) if date and date[:4].isdigit() else None), title=title,
                url=url, original_facts=facts, missing_fields=list(missing), engine_ci=ci,
                engine_ci_not_built_reason=None if ci is not None else (ci_reason or "insufficient facts"),
                assumptions_added=[{"id": a[0], "assumption": a[1], "reason": a[2]} for a in assumptions],
                completeness=completeness, stages_testable=stages or {}, planner=planner, publisher=publisher,
                access=access, licence=licence, pmap=list(pmap), pi=pi, notes=notes)


def rec(summary, *, alloc=None, ss=None, roth=None, outcomes=None, quotes=(), **kw):
    d = {"summary": summary, "target_allocation": alloc, "ss_decision": ss, "roth_or_withdrawal": roth,
         "published_outcomes": outcomes, "rationale_quotes": [{"q": q} for q in quotes]}
    d.update(kw)
    return d
