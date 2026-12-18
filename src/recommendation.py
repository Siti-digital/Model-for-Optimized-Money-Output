"""Step 8: the recommendation as something an advisor can act on and file.

Built from the finished trace (no new simulation):
- action calendar: what to do, year by year (trades from the step 5 ledger, Social Security, pension election,
  Roth conversions, Medicare / IRMAA and ACA years, RMDs, glide-path rebalancing);
- alternatives considered (Reg BI care obligation: reasonably available alternatives, incl. keeping today's plan);
- sensitivity: does the verdict survive other risk-aversion levels, forecast error and fresh futures;
- monitoring: when to rebalance and when to re-run the analysis;
- disclosures: what FINRA Rule 2214 asks of an investment analysis tool (methodology, assumptions, limitations,
  results vary with each use and over time, the universe of investments considered);
- client_report_html: one printable, self-contained page with all of the above.
"""
from __future__ import annotations

import html
from typing import Any, Dict, List, Optional

from models import Persona

DRIFT_ABS = 0.05  # rebalance a sleeve that drifts 5 points from target ...
DRIFT_REL = 0.25  # ... or 25% of its own target, whichever is smaller (the common "5/25" band rule)


def _m(x: float) -> str:
    return f"-${-x:,.0f}" if x < 0 else f"${x:,.0f}"


def _p(x: float, d: int = 0) -> str:
    return f"{x:.{d}%}"


# ---------------------------------------------------------------- action calendar

def roth_conversion_text(persona, bracket: float, conv_by_age, rmd_age: int, accounts_median=None) -> str:
    """One description of the Roth conversion choice, used by the summary actions and the action plan alike.

    The rule (src/engine.py): every retired year before RMDs start, convert IRA money up to the top of the bracket,
    but stay under the ACA 400%-of-poverty cliff before 65 and under the first IRMAA tier from 63 (that income sets
    Medicare premiums two years later). The typical (median) future then shows which years actually convert."""
    age0 = persona.age
    start = max(persona.retirement_age, age0)
    caps = []
    if getattr(persona, "pre_medicare_coverage", "aca") == "aca" and start < 65 \
            and getattr(persona, "conversion_aca_cap", True):
        caps.append("below the ACA premium-credit cliff until 65")
    if getattr(persona, "conversion_irmaa_cap", True):
        caps.append("below the first Medicare IRMAA tier from 63")
    txt = (f"Convert IRA money to Roth each year from retirement ({start}) until RMDs start at {rmd_age}, up to the "
           f"top of the {bracket:.0%} bracket" + (f", staying {' and '.join(caps)}" if caps else ""))
    years = [(age0 + t, a) for t, a in enumerate(conv_by_age or []) if a > 1]
    if years:
        first, last = years[0][0], years[-1][0]
        tot = sum(a for _, a in years)
        span = f"at {first}" if first == last else f"from {first} to {last}"
        txt += (f". In the typical future this converts {span}, about {_m(tot)} in today's dollars"
                + (f" ({_why_conversions_stop(persona, last, accounts_median)})" if last < rmd_age - 1 else "")
                + "; pay the tax from the taxable account")
    return txt


def _why_conversions_stop(persona, last: int, acc) -> str:
    """Why the typical future stops converting before RMDs: the IRA is used up, or income leaves no room."""
    t = last - persona.age + 1
    if acc:
        left = sum((acc.get(k) or [0] * (t + 1))[min(t, len((acc.get(k) or [0])) - 1)] for k in ("trad_401k", "trad_ira"))
        if left < 1_000:
            return f"by {last + 1} the IRA and 401(k) are fully converted"
    return (f"from {last + 1}, Social Security and withdrawals leave no room under the bracket and the IRMAA "
            f"cap")


def action_calendar(persona: Persona, trace: Dict[str, Any], glide: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    rec = trace["recommendation"]
    best_id, ci_id = rec["best_id"], rec["ci_id"]
    cand = next(c for c in trace["optimizer"]["candidates"] if c["id"] == best_id)
    pol = cand["policy"]
    e = trace["engine"][best_id]
    age0 = persona.age
    items: Dict[int, List[Dict[str, str]]] = {}

    def add(age: int, kind: str, text: str):
        items.setdefault(age, []).append({"kind": kind, "text": text})

    # Trades: from the step 5 ledger (chosen option per holding; whole-portfolio schedule when it was chosen)
    led = trace.get("transition")
    if led and not rec.get("keep_current"):
        plan = led.get("plan") or {}
        best_plan = next((o for o in plan.get("options", []) if o["key"] == plan.get("best")), None)
        sales_by = (best_plan or {}).get("sales") or {}
        for h in led["holdings"]:
            chosen = next((o for o in h["options"] if o["kind"] == h["chosen"]), None)
            sales = sales_by.get(h["holding"]) or (chosen or {}).get("sales") or []
            label = f"{h['product']} in the {h['account'].replace('_', ' ')} account"
            if h["verdict"] in ("retain", "not_allowed") and not sales_by.get(h["holding"]):
                # kept, unless the whole-portfolio schedule that was chosen sells it
                add(age0, "hold", f"Keep {label} ({_m(h['value'])}): {h['reason']}")
                continue
            if not sales:
                add(age0, "trade", f"Move {label} ({_m(h['value'])}) to the target mix now")
            for s in sales:
                add(age0 + int(s["year"]), "trade", f"Sell {_m(s['amount'])} of {label} and buy the target mix")
    elif not rec.get("keep_current"):
        add(age0, "trade", "Rebalance every account to the recommended mix")
    if cand.get("weights") and not rec.get("keep_current"):
        add(age0, "monitor", f"Set rebalancing bands: {int(DRIFT_ABS * 100)} points or {int(DRIFT_REL * 100)}% of a "
                             f"sleeve's target, whichever is smaller; check at least once a year")
    if glide and not rec.get("keep_current"):
        yrs = int(glide["years"])
        add(age0, "glide", f"Glide path: each year move 1/{yrs} of the way from the starting mix to the ending mix, "
                           f"finishing at {age0 + yrs}; then keep the ending mix")
    # Working years, retirement
    if persona.retirement_age > age0:
        if (persona.annual_401k_contribution or 0) > 0:  # only for a client who saves in a 401(k)
            add(age0, "save", f"Keep 401(k) saving at the legal maximum until retirement at {persona.retirement_age}")
        wd = next((t for t in pol.get("text", []) if t.startswith("Withdrawals")), "")
        add(persona.retirement_age, "retire", "Retirement: spending is paid from Social Security, the pension and "
                                              "withdrawals" + (f" ({wd[len('Withdrawals: '):]})" if wd else ""))
    # Health insurance before Medicare
    if persona.pre_medicare_coverage == "aca" and persona.retirement_age < 65:
        add(max(age0, persona.retirement_age), "health",
            f"Marketplace (ACA) coverage until 65: keep reported income below 400% of the poverty line where the "
            f"plan allows (the premium credit stops above it)")
    add(63, "irmaa", "Medicare premiums at 65 depend on income at 63: conversions stay below the first IRMAA tier")
    add(65, "medicare", "Enroll in Medicare (Initial Enrollment Period: 3 months before to 3 months after the "
                        "65th birthday)")
    # Social Security
    add(pol["ss_claim_age"], "ss", f"Client claims Social Security at {pol['ss_claim_age']}")
    sp = persona.spouse
    if sp is not None and pol.get("spouse_ss_claim_age"):
        client_age = pol["spouse_ss_claim_age"] - sp.age + age0
        add(client_age, "ss", f"Spouse claims Social Security at {pol['spouse_ss_claim_age']} (client {client_age})")
    # Pension
    db = persona.db_pension
    if db:
        form = pol["db_election"]
        txt = {"lump_sum": f"Take the pension as a {_m(db.lump_sum)} lump sum by direct trustee-to-trustee rollover "
                           f"to the IRA (spouse's written consent required; document the rollover comparison)",
               "annuity": "Start the pension as a single-life annuity (spouse's written waiver required if married)",
               "joint_50": "Start the pension as a joint and 50% survivor annuity",
               "joint_100": "Start the pension as a joint and 100% survivor annuity"}.get(form, f"Pension: {form}")
        add(db.start_age, "pension", txt)
    # Roth conversions: the same text as the summary's actions, placed at the first year that converts
    conv = e.get("conversion_by_age") or []
    years_conv = [age0 + t for t, a in enumerate(conv) if a > 1]
    if years_conv and pol.get("roth_conversion_bracket"):
        add(years_conv[0], "roth", roth_conversion_text(persona, pol["roth_conversion_bracket"], conv,
                                                       trace["meta"]["rmd_start_age"], e.get("accounts_median")))
    # RMDs
    rmd_age = trace["meta"]["rmd_start_age"]
    add(rmd_age, "rmd", f"Required minimum distributions start at {rmd_age}")
    return [{"age": a, "year": 2026 + a - age0, "items": items[a]} for a in sorted(items)]


# ---------------------------------------------------------------- alternatives

def alternatives(trace: Dict[str, Any], limit: int = 8) -> List[Dict[str, Any]]:
    rec, ev = trace["recommendation"], trace["evaluator"]
    eng, checks = trace["engine"], ev["checks"]
    cands = {c["id"]: c for c in trace["optimizer"]["candidates"]}
    mix_type = {m["id"]: m["type"] for m in trace["optimizer"]["mixes"]}
    best_id, ci_id = rec["best_id"], rec["ci_id"]
    rows: List[Dict[str, Any]] = []
    seen = set()

    def row(cid: str, role: str):
        if cid in seen or cid not in eng:
            return
        seen.add(cid)
        e, c, k = eng[cid], cands[cid], checks.get(cid, {})
        rows.append({"id": cid, "role": role, "label": c["label"], "type": mix_type.get(c["mix_id"], "?"),
                     "ce": k.get("objective"), "p10": e["p10_at"].get(str(min(90, trace["inputs"]["persona"]["horizon_age"]))),
                     "success": e["success_probability"], "switching_cost": e["switch"]["total"],
                     "fee_rate": e["fee_rate"], "volatility": e["volatility"], "feasible": k.get("feasible"),
                     "why_not": "; ".join(k.get("reasons") or [])})

    row(best_id, "recommended")
    row(ci_id, "keep today's plan")
    # keep today's investments but change the retirement choices (claiming, pension, conversions, withdrawals):
    # the best of today's mix over every plan scored, not only the ranked survivors (it rarely survives the filter)
    keep_id = ev["verdict"].get("keep_investments_id")
    if keep_id:
        row(keep_id, "keep investments, change retirement choices")
    runner = ev["verdict"].get("runner_up_id")
    if runner:
        row(runner, "runner-up")
    # the best plan of every other mix type (house models, frontier, glide, transition-aware)
    ranking = ev["ranking"]
    for t in ("house", "frontier", "glide", "transition", "PI"):
        for cid in ranking:
            if mix_type.get(cands[cid]["mix_id"]) == t:
                row(cid, f"best {t}")
                break
        if len(rows) >= limit:
            break
    return rows


# ---------------------------------------------------------------- sensitivity, monitoring, disclosures

def sensitivity(trace: Dict[str, Any]) -> List[str]:
    ev = trace["evaluator"]
    v = ev["verdict"]
    out = []
    g = v.get("ce_gain_by_gamma") or {}
    if g:
        out.append("Risk-adjusted spending gain over today's plan at risk aversion "
                   + ", ".join(f"{float(k):g}: {x:+.0%}" for k, x in sorted(g.items(), key=lambda kv: float(kv[0])))
                   + f" (the hurdle is {v['hurdle']:.0%}).")
    conf = ev.get("confirmation") or {}
    if conf.get("text"):
        out.append(conf["text"])
    rs = ev.get("recommendation_stability") or {}
    if rs.get("winner_beats_current") is not None:
        out.append(f"Under {rs['n_perturbations']} alternative forecasts drawn from the firms' disagreement, the "
                   f"recommendation beats today's plan in {rs['winner_beats_current']:.0%} of them and is the single best "
                   f"of the {len(rs['plans_compared'])} plans compared in {rs['winner_stays_best']:.0%}."
                   + (f" Its gain in risk-adjusted spending over today's plan ranges from "
                      f"{rs['gain_vs_current']['min']:+.0%} to {rs['gain_vs_current']['max']:+.0%} across those forecasts "
                      f"(median {rs['gain_vs_current']['median']:+.0%})." if rs.get("gain_vs_current") else ""))
    val = trace.get("validation") or {}
    mv = val.get("model_vote") or {}
    if mv.get("rows"):
        gains = [r["gain"] for r in mv["rows"] if "gain" in r]
        out.append(f"Market models: the gain over today's plan clears the {mv['hurdle']:.0%} hurdle under "
                   f"{mv['share_clearing_hurdle']:.0%} of {len(gains)} return models (from {min(gains):+.0%} to "
                   f"{max(gains):+.0%}); {'robust' if mv['robust'] else 'not robust'} by the {mv['required_share']:.0%} rule.")
    sv = val.get("sensitivity") or {}
    if sv.get("rows"):
        top = sv["rows"][0]
        out.append(f"Biggest single sensitivity: {top['input'].lower()} ({top['step']}) moves the gain to "
                   f"{top['low']:+.0%} / {top['high']:+.0%}" + (f"; the verdict flips with: {', '.join(sv['flips_verdict'])}."
                                                                if sv["flips_verdict"] else "; no single step flips the verdict."))
    st_rows = val.get("stress_replays") or []
    if st_rows:
        met = sum(1 for r in st_rows if r.get("within_target"))
        out.append(f"Real crises replayed (2000-02, 2008-09, 2020, 2022, from retirement and from 70): the recommendation "
                   f"meets the {trace['inputs']['persona']['min_success_probability']:.0%} target in {met} of {len(st_rows)}.")
    bt = backtest_note(trace)
    if bt:
        out.append(bt)
    st = trace["recommendation"].get("stress")
    if st and st.get("plans"):
        b, c = st["plans"].get(trace["recommendation"]["best_id"]), st["plans"].get(trace["recommendation"]["ci_id"])
        if b and c:
            out.append(f"Stress test ({st['scenario']['name']}): money lasts in "
                       f"{b['success_probability']:.0%} of futures with the recommendation, {c['success_probability']:.0%} "
                       f"with today's plan.")
    return out


def backtest_note(trace: Dict[str, Any]) -> Optional[str]:
    """History versus forecast, said plainly: the longest rolling back-test window, recommended mix vs today's."""
    bt = trace.get("backtest") or {}
    roll = [r for r in bt.get("rolling", []) if r.get("n_windows")]
    if not roll:
        return None
    yrs = max(r["window_years"] for r in roll)
    rec = next((r for r in roll if r["plan_id"] == "REC" and r["window_years"] == yrs), None)
    ci = next((r for r in roll if r["plan_id"] == "CI" and r["window_years"] == yrs), None)
    if not rec or not ci or rec.get("share_beating_ci") is None:
        return None
    share = rec["share_beating_ci"]
    tp = bt.get("test_period", {})
    text = (f"History check ({tp.get('first_month')} to {tp.get('last_month')}, {rec['n_windows']} rolling {yrs}-year "
            f"windows, after fees, taxes and switching costs): the recommended mix beat today's portfolio in "
            f"{share:.0%} of windows (median {rec['annualised_median']:.2%} a year vs {ci['annualised_median']:.2%}; "
            f"worst drawdown {rec['max_drawdown_worst']:.0%} vs {ci['max_drawdown_worst']:.0%}).")
    stt = (bt.get("full_period") or {}).get("sharpe_test")
    if stt:
        text += (f" Over the whole period ({stt['months']} months) the Sharpe ratio is {stt['sharpe_recommended']:.2f} "
                 f"against {stt['sharpe_current']:.2f} (p = {stt['p_value']:.2f}; "
                 + ("a real difference" if stt["significant_at_10pct"] else "not a significant difference") + ").")
    if share < 0.5:
        text += (" Recent history favoured what the client holds now; the recommendation rests on forward-looking "
                 "assumptions from 11 firms, which do not expect that history to repeat. One historical path is not a "
                 "forecast, and the client should know about this disagreement.")
    return text


def monitoring(persona: Persona, trace: Dict[str, Any]) -> List[str]:
    best = trace["engine"][trace["recommendation"]["best_id"]]
    t65 = 65 - persona.age
    band = best["bands"]["p25"][t65] if 0 <= t65 < len(best["bands"]["p25"]) else None
    out = [
        "Review once a year: update balances, cost basis, income and spending, and re-run the analysis.",
        f"Rebalance when a sleeve drifts more than {int(DRIFT_ABS * 100)} points or {int(DRIFT_REL * 100)}% of its target "
        f"(whichever is smaller), using new money and withdrawals first, sales inside IRAs next, taxable sales last.",
        "Re-run at once after a market fall of 20% or more, a change in tax law, a new capital market assumptions "
        "release, a change in health, marriage status, job or retirement date, or an inheritance.",
    ]
    if band is not None:
        out.append(f"Early warning: if after-tax wealth at 65 is below {_m(band)} (today's dollars; 1 future in 4 is "
                   f"lower), revisit spending, retirement date or the claiming ages.")
    return out


def disclosures(persona: Persona, trace: Dict[str, Any]) -> List[str]:
    m = trace["meta"]
    mm = m.get("market_model") or {}
    n_prod = len(trace["inputs"]["products"])
    mk = trace["inputs"].get("market") or {}
    src = (mk.get("source") or {}).get("name", "capital market assumptions")
    return [
        "IMPORTANT: The projections or other information generated by this tool regarding the likelihood of various "
        "investment outcomes are hypothetical in nature, do not reflect actual investment results and are not "
        "guarantees of future results.",
        f"Methodology: {m['n_paths']:,} simulated futures, year by year from age {persona.age} to {persona.horizon_age}, "
        f"with federal and state tax, required distributions, Social Security, pension, Medicare and Marketplace "
        f"premiums. Every plan is simulated on the same futures. " + " ".join(t for t in mm.get("text", []) if t),
        f"Assumptions: expected returns, volatilities and correlations from {src}; inflation averaging "
        f"{persona.inflation:.1%}; spending of {_m(persona.annual_spending_real)} a year in today's dollars; the "
        f"client and spouse planned to {persona.horizon_age}; current tax law (2026), indexed with inflation.",
        "Limitations: returns are simulated from assumptions, not history; real markets can be worse than any "
        "simulated future. Fund fees are included; trading costs are estimates. Taxes are simplified (for example "
        "state rules are approximated). Results depend on the information provided.",
        "Results may vary with each use and over time: new market assumptions, new balances or a different number of "
        "simulated futures change the numbers.",
        f"Investments considered: the {n_prod} products in the firm's catalogue (ETFs, mutual funds, annuities, CDs and "
        f"savings products); other investments not considered could have produced better or worse results.",
    ]


# ---------------------------------------------------------------- client report (printable HTML)

def _balance_html(trace: Dict[str, Any]) -> str:
    b = trace["inputs"].get("balance_sheet") or {}
    if not b or b.get("error"):
        return ""
    a = b["assets"]
    rows = "".join(f"<tr><td>{k}</td><td>{_m(v)}</td></tr>" for k, v in (
        ("Investments today", a["portfolio"]), ("Future 401(k) saving", a["future_saving"]),
        ("Social Security", a["social_security"]), ("Pension", a["pension"]), ("Total", b["assets_total"]),
        ("Retirement spending (cost today)", b["liabilities"])))
    return (f"<h2>Your household balance sheet</h2><p>{html.escape(b['text'])}</p>"
            f"<table><tr><th>Present value, today's dollars</th><th></th></tr>{rows}</table>"
            f"<p class='small'>{html.escape(b['rate_source'])}; {html.escape(b['basis'])}.</p>")


def client_report_html(persona: Persona, trace: Dict[str, Any], step8: Dict[str, Any]) -> str:
    rec, ev = trace["recommendation"], trace["evaluator"]
    best, ci = trace["engine"][rec["best_id"]], trace["engine"][rec["ci_id"]]
    v = ev["verdict"]
    age_eval = str(min(90, persona.horizon_age))
    esc = html.escape

    def li(xs):
        return "".join(f"<li>{esc(x)}</li>" for x in xs)

    cal = "".join(
        f"<tr><td>{r['year']}</td><td>{r['age']}</td><td><ul>{li(i['text'] for i in r['items'])}</ul></td></tr>"
        for r in step8["calendar"])
    alt = "".join(
        f"<tr><td>{esc(a['role'])}</td><td>{esc(a['type'])}</td>"
        f"<td>{_m(a['ce']) + '/yr' if a['ce'] is not None else '–'}</td><td>{_m(a['p10'] or 0)}</td>"
        f"<td>{_p(a['success'], 1)}</td><td>{_m(a['switching_cost'])}</td><td>{_p(a['fee_rate'], 2)}</td>"
        f"<td>{esc(a['why_not'] or ('recommended' if a['role'] == 'recommended' else 'lower risk-adjusted spending'))}</td></tr>"
        for a in step8["alternatives"])
    verdict_word = {"switch": "Change the plan", "retain": "Keep the current plan",
                    "no_plan_meets_target": "No plan meets the goal"}.get(v["verdict"], v["verdict"])
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Retirement recommendation</title>
<style>
body{{font:14px/1.55 Georgia,serif;color:#1d1d1b;background:#fff;max-width:860px;margin:32px auto;padding:0 16px}}
h1{{font-size:26px;margin:0 0 4px}} h2{{font-size:17px;margin:28px 0 8px;border-bottom:1px solid #ccc;padding-bottom:4px}}
.lede{{color:#555}} table{{border-collapse:collapse;width:100%;font:12.5px/1.45 system-ui,sans-serif}}
td,th{{border-bottom:1px solid #e3e3e3;padding:6px 8px;text-align:left;vertical-align:top}} th{{background:#f4f4f2}}
td ul{{margin:0;padding-left:16px}} .kpi{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:8px}}
.kpi div{{border:1px solid #ddd;border-radius:6px;padding:8px 10px}} .kpi b{{display:block;font-size:18px}}
.small{{font-size:11.5px;color:#555}} @media print{{body{{margin:0}} h2{{break-after:avoid}} tr{{break-inside:avoid}}}}
</style></head><body>
<h1>Retirement recommendation</h1>
<p class="lede">{esc(persona.name)} · prepared {esc(step8['as_of'])} · for discussion with your advisor</p>
<h2>Recommendation: {esc(verdict_word)}</h2>
<p>{esc(v['reason'])}</p>
<div class="kpi">
<div><span class="small">Risk-adjusted spending</span><b>{_m(v['ces'].get(rec['best_id'], 0))}/yr</b><span class="small">today's plan {_m(v['ces'].get(rec['ci_id'], 0))}/yr</span></div>
<div><span class="small">Bad-case wealth at {age_eval}</span><b>{_m(best['p10_at'][age_eval])}</b><span class="small">today's plan {_m(ci['p10_at'][age_eval])}</span></div>
<div><span class="small">Money lasts to {persona.horizon_age}</span><b>{_p(best['success_probability'], 1)}</b><span class="small">today's plan {_p(ci['success_probability'], 1)}</span></div>
<div><span class="small">Cost to switch</span><b>{_m(best['switch']['total'])}</b><span class="small">tax {_m(best['switch']['tax'])} · charges {_m(best['switch']['exit'])}</span></div>
</div>
{_balance_html(trace)}
<h2>What to do, and when</h2>
<table><tr><th>Year</th><th>Age</th><th>Actions</th></tr>{cal}</table>
<h2>Why this plan</h2><ul>{li(rec['explanation'])}</ul>
<h2>Alternatives considered</h2>
<table><tr><th>Option</th><th>Type</th><th>Risk-adjusted spending</th><th>Bad case at {age_eval}</th><th>Lasts to {persona.horizon_age}</th><th>Switch cost</th><th>Fund fees</th><th>Why not chosen</th></tr>{alt}</table>
<h2>How sure are we</h2><ul>{li(step8['sensitivity'])}</ul>
<h2>Suitability</h2><ul>{li(rec['suitability'])}</ul>
<h2>Keeping the plan on track</h2><ul>{li(step8['monitoring'])}</ul>
<h2>Important information</h2><div class="small"><ul>{li(step8['disclosures'])}</ul></div>
</body></html>"""


def build(persona: Persona, trace: Dict[str, Any], glide: Optional[Dict[str, Any]] = None,
          as_of: Optional[str] = None) -> Dict[str, Any]:
    import datetime as _dt
    out = {"as_of": as_of or _dt.date.today().isoformat(),
           "calendar": action_calendar(persona, trace, glide),
           "alternatives": alternatives(trace),
           "sensitivity": sensitivity(trace),
           "monitoring": monitoring(persona, trace),
           "disclosures": disclosures(persona, trace)}
    out["client_report_html"] = client_report_html(persona, trace, out)
    return out
