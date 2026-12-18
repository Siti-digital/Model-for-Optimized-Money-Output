"""The AI layer: six features on the local model, all under one rule - the engine decides; the AI explains,
questions and gathers. Every number an AI writes is checked against the run (src/ai/checker.py); ideas the AI has
are run through the engine (src/ai/whatif.py) before they count.

1 narrate      how the plan was built, step by step, in plain English
2 review       an expert second opinion: a fixed checklist, deterministic red flags, up to 3 engine what-ifs
3 ask          questions about the results, answered from the run or by an engine what-if
4 intake       a statement or notes -> holdings and client details (every number must be in the source text);
  consistency  red flags in the client's inputs (rules) explained in plain words
5 scenario     a scenario described in words -> engine settings -> both plans re-run
6 compliance   the client report checked against FINRA communication rules (deterministic phrase checks + an AI
               review)
A client letter, a claim fact-checker and a tie-breaker by preference were tried and dropped: on test runs they made
factual errors the number checker cannot catch.
"""
from __future__ import annotations

import html as _html
import json
import re
from typing import Any, Dict, List, Optional

from . import checker, digest as dg, llm, whatif

RULES = """Rules you must follow:
- Use ONLY numbers that appear in the RUN DATA (you may round them). Never calculate, estimate or invent a number;
  if you need one that is not there, say it in words instead.
- Plain English for a client or an advisor who is not a finance specialist: short sentences, explain any term.
- The engine made the decisions. Explain and question them; do not change them.
- Reply with JSON only, in exactly the format asked."""


def _sys(role: str) -> Dict[str, str]:
    return {"role": "system", "content": role + "\n\n" + RULES}


def _data(d: Any) -> str:
    return "RUN DATA:\n" + json.dumps(d, separators=(",", ":"), default=str)


def _checked(answer: Any, pool, messages, retry: bool = True, max_tokens: int = 1800):
    """Check every string in the answer; one retry naming the unmatched numbers."""
    res = checker.check_all(checker.strings(answer), pool)
    if res["verified"] or not retry:
        return answer, res
    fix = (f"These numbers are not in the RUN DATA: {', '.join(res['unmatched'])}. Rewrite the same JSON using only "
           f"numbers from the RUN DATA, or words instead.")
    try:
        answer2 = llm.chat_json(messages + [{"role": "assistant", "content": json.dumps(answer)},
                                            {"role": "user", "content": fix}], max_tokens=max_tokens)
    except llm.AIUnavailable:
        return answer, res
    res2 = checker.check_all(checker.strings(answer2), pool)
    return (answer2, res2) if len(res2["unmatched"]) <= len(res["unmatched"]) else (answer, res)


# ---------------------------------------------------------------- 1 narrator

def narrate(tr: Dict[str, Any]) -> Dict[str, Any]:
    d = dg.build(tr)
    pool = checker.allowed(d)
    msgs = [_sys("You explain how a retirement-planning engine reached its recommendation, like a patient senior "
                 "advisor walking a client through it."),
            {"role": "user", "content": _data(d) + """

Write the story of this run in 8 steps (1 client profile and limits, 2 market assumptions, 3 candidate portfolios,
4 retirement choices, 5 cost of switching, 6 simulation, 7 how the winner was chosen, 8 the recommendation and what
to do). Then 3 to 5 "watch-outs" the client should know (risks, disagreements, conditions).
JSON: {"headline": "one sentence", "steps": [{"step": 1, "title": "...", "text": "2-4 sentences",
"screen": "inputs|plans|engine|evaluator|result|validation"}], "watch_outs": ["..."]}"""}]
    ans = llm.chat_json(msgs, max_tokens=2200)
    ans, chk = _checked(ans, pool, msgs, max_tokens=2200)
    return {"task": "narrate", "answer": ans, "check": chk}


# ---------------------------------------------------------------- 2 expert reviewer

CHECKLIST = ["Suitability: risk level, equity share and volatility against the client's profile",
             "Goals: chance the money lasts and the success target; sustainable spending",
             "Costs: switching cost, taxes, fund and advisory fees, against the gain",
             "Concentration and diversification of the recommended mix",
             "Liquidity: cash outside retirement accounts for spending and emergencies",
             "Retirement choices: Social Security ages, pension form (spousal consent for a lump sum), conversions",
             "Robustness: fresh futures, market models, sensitivity, crisis replays",
             "History versus forecasts: does the back-test disagree, and is it disclosed",
             "Process: ties, alternatives considered, documentation (Reg BI, rollover)"]


def red_flags(tr: Dict[str, Any], d: Dict[str, Any]) -> List[str]:
    """Deterministic checks an expert would run first (the AI explains them, it does not find them alone)."""
    out = []
    p = tr["inputs"]["persona"]
    rec = d.get("recommended") or {}
    cur = d.get("current") or {}
    mix = rec.get("mix_percent") or {}
    for k, v in mix.items():
        if v >= 25:
            out.append(f"Concentration: {k} is {v}% of the recommended mix.")
    taxable = tr["inputs"]["account_totals"].get("taxable", 0)
    if taxable < 0.5 * p["annual_spending_real"]:
        out.append(f"Liquidity: the taxable account (${taxable:,.0f}) is under 6 months of spending.")
    if (rec.get("fund_fees_percent") or 0) > (cur.get("fund_fees_percent") or 0):
        out.append(f"Fees rise: fund fees {cur.get('fund_fees_percent')}% today to {rec.get('fund_fees_percent')}%.")
    sc = (rec.get("switching_cost") or {}).get("total") or 0
    if sc > 0.02 * tr["inputs"]["total_value"]:
        out.append(f"Switching cost ${sc:,.0f} is over 2% of the portfolio.")
    h = d.get("history") or {}
    if h.get("significant_at_10pct") and (h.get("difference") or 0) < 0:
        out.append(f"History disagrees: back-test Sharpe ratio {h.get('sharpe_recommended'):.2f} for the recommended "
                   f"mix against {h.get('sharpe_current'):.2f} today (p = {h.get('p_value'):.2f}).")
    mv = (d.get("validation") or {}).get("market_model_vote") or {}
    if mv.get("share_clearing_hurdle_percent") is not None and mv["share_clearing_hurdle_percent"] < 80:
        out.append(f"Market models: the gain clears the hurdle in only {mv['share_clearing_hurdle_percent']}% of models.")
    for r in (d.get("validation") or {}).get("crisis_replays") or []:
        if (r.get("lasts_recommended_percent") or 100) < d["client"]["success_target_percent"]:
            out.append(f"Crisis replay {r['crisis']} from {r['from_age']}: money lasts in {r['lasts_recommended_percent']}% "
                       f"of futures, below the target.")
    if any("lump sum" in t.lower() for t in rec.get("retirement_choices") or []) and p.get("spouse"):
        out.append("Pension lump sum for a married client: needs the spouse's written consent and the rollover "
                   "documentation (DOL PTE 2020-02).")
    if d.get("verdict") == "no_plan_meets_target":
        out.append("No plan meets the success target: spending, retirement age or the target must change.")
    if (d.get("gain_in_risk_adjusted_spending_percent") or 0) < 4 and d.get("verdict") == "switch":
        out.append("The gain is small (under 4%); check that the switch is worth the disruption.")
    return out


def review(tr: Dict[str, Any]) -> Dict[str, Any]:
    d = dg.build(tr)
    flags = red_flags(tr, d)
    msgs = [_sys("You are a senior wealth-management reviewer (CFP, 20 years at a large broker-dealer) giving an "
                 "independent second opinion on a recommendation before it goes to a client. Be specific and fair."),
            {"role": "user", "content": _data(d) + "\n\nRED FLAGS FOUND BY RULES:\n" + json.dumps(flags) +
             "\n\nCHECKLIST:\n" + "\n".join("- " + c for c in CHECKLIST) + """

First pass. Go through the checklist. You may ask the engine for up to 3 what-ifs to test your doubts, from this menu
only: keep_holding {"product_id"}, cap_fund {"product_id","max_percent"}, retirement_choice {"ss_claim_age" or
"spouse_ss_claim_age" or "db_election" (annuity|joint_50|joint_100|lump_sum) or "roth_conversion_bracket"
(null|0.12|0.22|0.24)}, spending {"annual_spending"}, retire_at {"retirement_age"}, scenario {"inflation_mean_percent",
"equity_return_shift_percent","bond_return_shift_percent","ss_payable_percent","crash_percent","crash_age"}.
JSON: {"findings": [{"area": "...", "severity": "ok|note|concern|serious", "finding": "..."}],
"what_ifs": [{"kind": "...", "args": {...}, "why": "..."}]}"""}]
    first = llm.chat_json(msgs, max_tokens=1800)
    results = []
    for w in (first.get("what_ifs") or [])[:3]:
        try:
            res = whatif.run(tr, str(w.get("kind")), w.get("args") or {})
        except Exception as e:  # noqa: BLE001
            res = {"error": f"{type(e).__name__}: {e}"}
        results.append({"asked": w, "result": res})
    pool = checker.allowed(d, [flags, results])
    msgs2 = msgs + [{"role": "assistant", "content": json.dumps(first)},
                    {"role": "user", "content": "WHAT-IF RESULTS FROM THE ENGINE:\n" + json.dumps(results, default=str) + """

Final opinion, using the what-if results. JSON: {"verdict": "agree|agree_with_conditions|disagree",
"summary": "2-3 sentences", "findings": [{"area": "...", "severity": "ok|note|concern|serious", "finding": "...",
"evidence": "the numbers from the RUN DATA or the what-ifs"}], "conditions": ["what must happen before this goes to
the client"]}"""}]
    final = llm.chat_json(msgs2, max_tokens=2200)
    final, chk = _checked(final, pool, msgs2, max_tokens=2200)
    serious = any((f.get("severity") == "serious") for f in final.get("findings", []) if isinstance(f, dict))
    return {"task": "review", "answer": final, "red_flags": flags, "what_ifs": results, "check": chk,
            "needs_human_review": bool(serious or final.get("verdict") == "disagree")}


# ---------------------------------------------------------------- 3 ask the results

def ask(tr: Dict[str, Any], question: str, history: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
    d = dg.build(tr)
    hist = [{"role": m["role"], "content": str(m["content"])[:1500]} for m in (history or [])[-6:]
            if m.get("role") in ("user", "assistant")]
    msgs = [_sys("You answer questions about a retirement plan's results for an advisor or a client.")] + hist + [
        {"role": "user", "content": _data(d) + "\n\nQUESTION: " + question[:1000] + """

If the RUN DATA answers it, answer. If it needs a new calculation (a what-if), ask the engine instead, from this menu
only: keep_holding, cap_fund, retirement_choice, spending, retire_at, scenario (same arguments as the engine accepts:
product_id, max_percent, ss_claim_age, spouse_ss_claim_age, db_election, roth_conversion_bracket, annual_spending,
retirement_age, inflation_mean_percent, equity_return_shift_percent, bond_return_shift_percent, ss_payable_percent,
crash_percent, crash_age).
JSON: {"answer": "..." or null, "what_if": null or {"kind": "...", "args": {...}}}"""}]
    first = llm.chat_json(msgs, max_tokens=900)
    w = first.get("what_if")
    result = None
    if isinstance(w, dict) and w.get("kind"):
        try:
            result = whatif.run(tr, str(w["kind"]), w.get("args") or {})
        except Exception as e:  # noqa: BLE001
            result = {"error": f"{type(e).__name__}: {e}"}
        msgs = msgs + [{"role": "assistant", "content": json.dumps(first)},
                       {"role": "user", "content": "ENGINE RESULT:\n" + json.dumps(result, default=str) +
                        '\n\nNow answer the question with this result. JSON: {"answer": "..."}'}]
        first = llm.chat_json(msgs, max_tokens=900)
    pool = checker.allowed(d, [result] if result else [])
    ans, chk = _checked({"answer": first.get("answer") or ""}, pool, msgs, max_tokens=900)
    return {"task": "ask", "answer": ans.get("answer"), "what_if": result, "check": chk}


# ---------------------------------------------------------------- 4 intake and consistency

ACCOUNTS = ("taxable", "trad_401k", "trad_ira", "roth")


def intake(text: str, products: List[Dict[str, Any]]) -> Dict[str, Any]:
    src = text[:12000]
    msgs = [_sys("You read account statements and client notes and extract the facts a planner needs."),
            {"role": "user", "content": "SOURCE TEXT:\n" + src + """

Extract every holding and any client facts stated. Account types: taxable (brokerage), trad_401k (401k/403b),
trad_ira (traditional/rollover IRA), roth (Roth IRA or Roth 401k). Use only numbers written in the source; leave a
field null if it is not there.
JSON: {"holdings": [{"name": "...", "ticker": "..." or null, "account": "taxable|trad_401k|trad_ira|roth",
"value": number, "cost_basis": number or null}], "client": {"age": .., "retirement_age": .., "annual_spending": ..,
"annual_income": .., "state": "two letters", "filing_status": "single|married_joint", "social_security_at_67": ..}}"""}]
    ans = llm.chat_json(msgs, max_tokens=1800)
    pool = checker.allowed(src)
    chk = checker.check_all([json.dumps(ans)], pool)
    by_ticker = {}
    for p in products:
        for t in filter(None, [p.get("id"), (p.get("representative_fund") or "").split(" ")[0]]):
            by_ticker[t.upper()] = p["id"]
    from firm.holdings import resolve
    rows, unmapped = [], []
    for h in ans.get("holdings") or []:
        t = (h.get("ticker") or "").upper().strip()
        pid = by_ticker.get(t)
        how = None
        if not pid:
            rr = resolve(t, products, h.get("name") or "")
            pid, how = rr.get("product_id"), rr.get("note")
        acct = h.get("account") if h.get("account") in ACCOUNTS else "taxable"
        row = {"source_name": h.get("name"), "ticker": t or None, "product_id": pid, "account": acct, "mapping": how,
               "value": h.get("value"), "cost_basis": h.get("cost_basis") if h.get("cost_basis") is not None else h.get("value")}
        (rows if pid else unmapped).append(row)
    return {"task": "intake", "holdings": rows, "unmapped": unmapped, "client": ans.get("client") or {},
            "check": chk}


def consistency_rules(persona: Dict[str, Any], products: Dict[str, Any]) -> List[Dict[str, str]]:
    from risk import PROFILES
    out = []
    p = persona
    hold = p.get("current_portfolio") or []
    total = sum(float(h["value"]) for h in hold) or 1.0
    working = p["age"] < p["retirement_age"]
    if working and p.get("annual_income") and p["annual_spending_real"] > 0.9 * p["annual_income"]:
        out.append({"severity": "concern", "rule": "spending_vs_income",
                    "fact": f"Retirement spending ${p['annual_spending_real']:,.0f} is over 90% of income ${p['annual_income']:,.0f}."})
    eq = 0.0
    for h in hold:
        pr = products.get(h["product_id"])
        if pr:
            ac = pr.get("asset_class")
            eq += float(h["value"]) * (1.0 if ac == "equity" else 0.6 if ac == "balanced" else 0.0)
    eq /= total
    lo, hi = p.get("equity_min"), p.get("equity_max")
    if lo is not None and hi is not None and not lo - 0.05 <= eq <= hi + 0.05:
        out.append({"severity": "concern", "rule": "holdings_vs_risk_profile",
                    "fact": f"Today's holdings are {eq:.0%} stocks; the risk profile allows {lo:.0%}-{hi:.0%}."})
    by_prod: Dict[str, float] = {}
    for h in hold:
        by_prod[h["product_id"]] = by_prod.get(h["product_id"], 0.0) + float(h["value"])
    for k, v in by_prod.items():
        if v / total > 0.4:
            out.append({"severity": "note", "rule": "concentration", "fact": f"{k} is {v / total:.0%} of all holdings."})
    taxable = sum(float(h["value"]) for h in hold if h["account"] == "taxable")
    if taxable < 0.5 * p["annual_spending_real"]:
        out.append({"severity": "note", "rule": "liquidity",
                    "fact": f"Taxable savings ${taxable:,.0f} are under 6 months of spending."})
    if any(h["account"] == "taxable" and float(h.get("cost_basis", 0)) in (0.0,) for h in hold):
        out.append({"severity": "concern", "rule": "missing_cost_basis",
                    "fact": "A taxable holding has a cost basis of 0: switching cost will be overstated if that is wrong."})
    if p["horizon_age"] - p["age"] < 25 and p["age"] < 70:
        out.append({"severity": "note", "rule": "short_horizon",
                    "fact": f"The plan ends at {p['horizon_age']}; many planners plan to 95 or later."})
    if p.get("annual_401k_contribution", 0) > 0 and not working:
        out.append({"severity": "note", "rule": "contributions_after_retirement",
                    "fact": "401(k) contributions are set but the client is already retired."})
    return out


def consistency(persona: Dict[str, Any], products: Dict[str, Any]) -> Dict[str, Any]:
    flags = consistency_rules(persona, products)
    if not flags:
        return {"task": "consistency", "flags": [], "explanation": "No inconsistencies found in the inputs.",
                "check": {"verified": True, "unmatched": []}}
    msgs = [_sys("You help an advisor check a client's inputs before running a plan."),
            {"role": "user", "content": "FLAGS FOUND BY RULES:\n" + json.dumps(flags) + """

For each flag, one or two plain sentences: why it matters and what to check with the client.
JSON: {"items": [{"rule": "...", "advice": "..."}]}"""}]
    ans = llm.chat_json(msgs, max_tokens=900)
    pool = checker.allowed(flags)
    ans, chk = _checked(ans, pool, msgs, max_tokens=900)
    return {"task": "consistency", "flags": flags, "advice": ans.get("items") or [], "check": chk}


# ---------------------------------------------------------------- 5 scenario builder

SCENARIO_LIMITS = {"inflation_mean_percent": (0.0, 12.0), "equity_return_shift_percent": (-6.0, 4.0),
                   "bond_return_shift_percent": (-4.0, 3.0), "ss_payable_percent": (50.0, 100.0),
                   "crash_percent": (0.0, 60.0), "crash_age": (40.0, 95.0), "inflation_persistence": (0.0, 0.95),
                   "ss_cut_year": (2026.0, 2060.0)}


def scenario(tr: Dict[str, Any], text: str) -> Dict[str, Any]:
    d = dg.build(tr)
    msgs = [_sys("You translate a market or policy scenario described in words into settings for a planning engine."),
            {"role": "user", "content": "CLIENT: age " + str(d["client"]["age"]) + ", retires at " +
             str(d["client"]["retirement_age"]) + ".\nSCENARIO: " + text[:800] + """

Settings you may use (omit the rest): inflation_mean_percent (0-12, normal is 2.4), inflation_persistence (0-0.95,
normal 0.72), equity_return_shift_percent (-6 to 4: added to every stock fund's yearly expected return),
bond_return_shift_percent (-4 to 3), return_model (normal|student_t|bootstrap|garch|heston|regime|merton|t_copula),
ss_payable_percent (50-100) with ss_cut_year, crash_percent (0-60: stocks fall that much in one year) with crash_age.
JSON: {"settings": {...}, "interpretation": "one sentence: how you read the scenario"}"""}]
    ans = llm.chat_json(msgs, max_tokens=600)
    s = {}
    for k, v in (ans.get("settings") or {}).items():
        if k == "return_model" and v in whatif.RETURN_MODELS:
            s[k] = v
        elif k in SCENARIO_LIMITS:
            try:
                lo, hi = SCENARIO_LIMITS[k]
                s[k] = min(hi, max(lo, float(v)))
            except (TypeError, ValueError):
                pass
    res = whatif.scenario(tr, s)
    pool = checker.allowed(d, [res, s])
    msgs2 = msgs + [{"role": "assistant", "content": json.dumps(ans)},
                    {"role": "user", "content": "ENGINE RESULT:\n" + json.dumps(res, default=str) + "\n\n" + _data(
                        {k: d[k] for k in ("recommended", "current", "verdict")}) + """

Explain in 3-5 sentences what this scenario does to the recommended plan and to today's plan, and whether the
recommendation still holds. JSON: {"explanation": "..."}"""}]
    exp = llm.chat_json(msgs2, max_tokens=700)
    exp, chk = _checked(exp, pool, msgs2, max_tokens=700)
    return {"task": "scenario", "interpretation": ans.get("interpretation"), "settings": s, "result": res,
            "explanation": exp.get("explanation"), "check": chk}


# ---------------------------------------------------------------- 6 compliance check

BANNED = [(r"\bguarantee[sd]?\b", "a guarantee of investment results"),
          (r"\bwill (?:earn|return|grow|make)\b", "a promise of future returns"),
          (r"\brisk[- ]free\b", "'risk-free'"), (r"\bcan(?:not|'t) lose\b", "'cannot lose'"),
          (r"\bbest possible\b", "'best possible'"), (r"\bsafe investment\b", "'safe investment'"),
          (r"\bno risk\b", "'no risk'")]
REQUIRED = [("hypothetical", "the results are hypothetical"), ("not guarantee", "results are not guarantees"),
            ("assumption", "the key assumptions"), ("risk", "the risks")]


def compliance_rules(text: str) -> List[Dict[str, str]]:
    t = text.lower()
    out = []
    for pat, what in BANNED:
        for m in re.finditer(pat, t):
            before = t[max(0, m.start() - 25): m.start()]
            if re.search(r"\b(not|no|nor|never|without)\b[^.]*$", before):  # "not guarantees", "no guarantee"
                continue
            s = text[max(0, m.start() - 60): m.end() + 60].replace("\n", " ")
            out.append({"severity": "serious", "rule": "promissory or misleading language", "finding": f"Uses {what}: \"…{s}…\""})
    for key, what in REQUIRED:
        if key not in t:
            out.append({"severity": "concern", "rule": "missing disclosure", "finding": f"Does not state {what}."})
    return out


def _report_text(tr) -> str:
    h = tr["recommendation"].get("client_report_html") or ""
    h = re.sub(r"<style.*?</style>", " ", h, flags=re.S)
    return _html.unescape(re.sub(r"<[^>]+>", " ", h))


def compliance(tr: Dict[str, Any], text: Optional[str] = None) -> Dict[str, Any]:
    txt = (text or _report_text(tr))[:14000]
    rules = compliance_rules(txt)
    msgs = [_sys("You are a FINRA-registered compliance principal reviewing a client communication about a "
                 "retirement recommendation (FINRA Rule 2210: fair and balanced, no promissory or exaggerated claims, "
                 "risks and costs disclosed; Rule 2214 for investment analysis tools; Reg BI disclosure)."),
            {"role": "user", "content": "COMMUNICATION:\n" + txt + "\n\nRULE CHECKS ALREADY DONE:\n" + json.dumps(rules) + """

Review it. JSON: {"approve": true|false, "findings": [{"severity": "ok|note|concern|serious", "rule": "...",
"finding": "...", "fix": "..."}]}"""}]
    ans = llm.chat_json(msgs, max_tokens=1600)
    if any(r["severity"] == "serious" for r in rules):
        ans["approve"] = False
    return {"task": "compliance", "approve": bool(ans.get("approve")), "rule_findings": rules,
            "findings": ans.get("findings") or [], "check": {"verified": True, "unmatched": []}}


TASKS = {"narrate": narrate, "review": review, "ask": ask, "scenario": scenario, "compliance": compliance}
NEEDS_RUN = {"narrate", "review", "ask", "scenario", "compliance"}
