"""A compact digest of one run (about 3,000 words of JSON) for the AI layer.

The model never sees the 24 MB trace: only what a reviewer needs, with every number rounded, so it fits the model's
context and every figure the AI may quote is in one place (the number checker compares against this digest).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional


def _returns(e: Dict[str, Any]) -> Dict[str, Any]:
    """Return a year after fees, before tax: the compound (annualised) figure when the run has it, else the average."""
    a = e.get("annualised_return")
    if a:
        return {"annualised_return_percent_typical_future": _p(a["median"], 2),
                "annualised_return_percent_range_p10_p90": [_p(a["p10"], 2), _p(a["p90"], 2)],
                "average_yearly_return_percent": _p(a["mean"], 2)}
    return {"average_yearly_return_percent": _p(e.get("expected_net_return", 0.0), 2)}


def _r(x, d=0):
    try:
        return round(float(x), d) if d else int(round(float(x)))
    except (TypeError, ValueError):
        return x


def _p(x, d=1):
    """A share as a percentage number (0.321 -> 32.1)."""
    try:
        return round(float(x) * 100, d)
    except (TypeError, ValueError):
        return x


def _plan(tr, cid) -> Optional[Dict[str, Any]]:
    if not cid or cid not in tr["engine"]:
        return None
    e = tr["engine"][cid]
    c = next(x for x in tr["optimizer"]["candidates"] if x["id"] == cid)
    chk = tr["evaluator"]["checks"].get(cid, {})
    age = str(min(90, tr["inputs"]["persona"]["horizon_age"]))
    w = tr["inputs"]["current_weights"] if c["is_ci"] else c["weights"]
    return {"id": cid, "label": c["label"], "is_current_portfolio": c["is_ci"],
            "mix_percent": {k: _p(v, 0) for k, v in sorted(w.items(), key=lambda kv: -kv[1]) if v >= 0.005},
            "retirement_choices": c["policy"]["text"],
            "risk_adjusted_spending_per_year": _r(chk.get("objective")),
            "bad_case_wealth_at_" + age: _r(e["p10_at"].get(age)),
            "median_wealth_at_" + age: _r(e["median_at"].get(age)),
            "chance_money_lasts_percent": _p(e["success_probability"]),
            "volatility_percent": _p(e["volatility"]), "fund_fees_percent": _p(e["fee_rate"], 2),
            **_returns(e),
            "switching_cost": {"tax": _r(e["switch"]["tax"]), "exit_charges": _r(e["switch"]["exit"]),
                               "total": _r(e["switch"]["total"])},
            "lifetime_tax_median": _r(e["lifetime_tax"]),
            "equity_percent": _p(e["exposures"]["equity"], 0)}


def build(tr: Dict[str, Any]) -> Dict[str, Any]:
    p = tr["inputs"]["persona"]
    ev = tr["evaluator"]
    v = ev["verdict"]
    rec = tr["recommendation"]
    rp = tr["inputs"].get("risk_profile") or {}
    bs = tr["inputs"].get("balance_sheet") or {}
    val = tr.get("validation") or {}
    risk = (tr.get("risk") or {}).get("plans") or {}
    led = tr.get("transition") or {}
    sp = p.get("spouse") or {}
    d: Dict[str, Any] = {
        "client": {
            "name": p.get("name"), "age": p["age"], "retirement_age": p["retirement_age"],
            "planning_age": p["horizon_age"], "spending_per_year_todays_dollars": _r(p["annual_spending_real"]),
            "state": p["state"], "filing_status": p["filing_status"], "total_investments": _r(tr["inputs"]["total_value"]),
            "accounts": {k: _r(x) for k, x in tr["inputs"]["account_totals"].items() if x},
            "spouse": {"age": sp.get("age"), "social_security_at_67": _r(sp.get("social_security_fra_benefit"))} if sp else None,
            "social_security_at_67": _r(p.get("social_security_fra_benefit")),
            "pension": p.get("db_pension"),
            "risk_profile": rp.get("name"), "volatility_limit_percent": _p(p["max_volatility"]),
            "equity_range_percent": [_p(p.get("equity_min", 0), 0), _p(p.get("equity_max", 1), 0)],
            "success_target_percent": _p(p["min_success_probability"], 0),
            "advisory_fee_percent": _p(p.get("advisory_fee") or 0, 2),
            "balance_sheet": bs.get("text"), "notes": p.get("notes"),
        },
        "market_model": (tr["meta"].get("market_model") or {}).get("text"),
        "search": {"mixes": len(tr["optimizer"]["mixes"]), "retirement_choice_sets": tr["optimizer"]["n_policies"],
                   "plans_built": tr["optimizer"].get("n_plans_built"), "plans_passing_limits": v.get("n_survivors"),
                   "plans_statistically_tied_with_winner": v.get("n_tied"), "dominated": v.get("n_dominated"),
                   "objective": ev.get("objective")},
        "verdict": v["verdict"], "reason": v["reason"],
        "gain_in_risk_adjusted_spending_percent": _p(v["ces_gain_vs_ci"] / max(v["ces"].get(rec["ci_id"], 1) or 1, 1)),
        "gain_by_risk_aversion_percent": {k: _p(x) for k, x in (v.get("ce_gain_by_gamma") or {}).items()},
        "recommended": _plan(tr, rec["best_id"]),
        "runner_up": _plan(tr, v.get("runner_up_id")),
        "current": _plan(tr, rec["ci_id"]),
        "fresh_futures_check": (ev.get("confirmation") or {}).get("text"),
        "how_sure": rec.get("sensitivity"),
        "transition": [{"holding": h["holding"], "value": _r(h["value"]), "verdict": h["verdict"],
                        "reason": h["reason"]} for h in led.get("holdings", [])][:14],
        "action_calendar": [{"year": r["year"], "age": r["age"], "actions": [i["text"] for i in r["items"]][:4]}
                            for r in rec.get("calendar", [])][:14],
        "alternatives": [{"option": a["role"], "type": a["type"], "risk_adjusted_spending": _r(a["ce"]),
                          "bad_case_wealth": _r(a["p10"]), "chance_lasts_percent": _p(a["success"]),
                          "switch_cost": _r(a["switching_cost"]), "not_chosen_because": a.get("why_not")}
                         for a in rec.get("alternatives", [])],
        "risk": {pid: {"label": x["label"][:60], "sustainable_spending": _r(x.get("sustainable_spending")),
                       "worst_1_in_20_year_loss_percent": _p((x["risk"] or {}).get("cvar95")),
                       "largest_fall_1_in_10_percent": _p((x["risk"] or {}).get("max_drawdown_p10"))}
                 for pid, x in risk.items()},
        "validation": {
            "market_model_vote": {"share_clearing_hurdle_percent": _p((val.get("model_vote") or {}).get("share_clearing_hurdle")),
                                  "gains_percent": {r["model"]: _p(r.get("gain")) for r in (val.get("model_vote") or {}).get("rows", [])}},
            "sensitivity": [{"input": r["input"], "step": r["step"], "gain_low_percent": _p(r["low"]),
                             "gain_high_percent": _p(r["high"])} for r in (val.get("sensitivity") or {}).get("rows", [])],
            "crisis_replays": [{"crisis": r["window"], "from_age": r["start_age"],
                                "lasts_recommended_percent": _p((r.get("recommended") or {}).get("success")),
                                "lasts_current_percent": _p((r.get("current") or {}).get("success"))}
                               for r in val.get("stress_replays", [])],
            "year1_hand_check_matches": (val.get("reconcile_year1") or {}).get("all_match"),
        },
        "history": ((tr.get("backtest") or {}).get("full_period") or {}).get("sharpe_test"),
        "back_test": _backtest(tr),
        "goal_status": _goal_status(tr),
        "tied_plans": tied_plans(tr),
        "advisor_notes": [n["title"] + ": " + n["text"] for n in rec.get("advisor_notes", [])][:8],
        "suitability": rec.get("suitability"),
    }
    return d


def _goal_status(tr: Dict[str, Any]) -> Dict[str, Any]:
    """Whether any plan reaches the client's success target and, if not, the numbers that explain it: the gap, the
    years to fund, the spending the recommended plan does sustain, and the levers (each a what-if the copilot can run)."""
    p = tr["inputs"]["persona"]
    rec = tr["recommendation"]
    e = tr["engine"]
    best, ci = e[rec["best_id"]], e[rec["ci_id"]]
    target = p["min_success_probability"]
    met = tr["evaluator"]["verdict"]["verdict"] != "no_plan_meets_target" and best["success_probability"] >= target - 1e-9
    out: Dict[str, Any] = {"target_met": met, "target_percent": _p(target, 0),
                           "best_plan_chance_percent": _p(best["success_probability"]),
                           "todays_chance_percent": _p(ci["success_probability"])}
    if met:
        return out
    risk = tr.get("risk") or {}
    sus = ((risk.get("plans") or {}).get(rec["best_id"]) or {}).get("sustainable_spending")
    out.update({
        "points_short": round((target - best["success_probability"]) * 100),
        "why": ("No mix or retirement choice reaches the target: the invested money cannot pay the spending for the "
                "whole retirement with that confidence. The model is not at fault; the goal as set is out of reach. "
                "Every test judged against the target (crisis replays included) therefore shows as missed; compare "
                "plans with each other instead."),
        "years_of_retirement": p["horizon_age"] - p["retirement_age"],
        "years_before_social_security": max(0, p["ss_claim_age"] - p["retirement_age"]),
        "spending_per_year": _r(p["annual_spending_real"]),
        "sustainable_spending_recommended_plan": _r(sus),
        "sustainable_spending_chance_percent": _p(1 - risk["ruin_target"], 0) if risk.get("ruin_target") is not None else None,
        "ways_to_close_the_gap": ["Spend less", "Retire later", "Save more before retiring",
                                  "Agree a lower success target with the client"],
        "how_to_test_them": ("spending less and retiring later are what-ifs on this analysis (kinds spending and "
                             "retire_at); saving more and a lower target are profile changes "
                             "(annual_401k_contribution, min_success_probability) for approval, then a re-run. "
                             "Describe them to the advisor in plain words, not these names."),
    })
    return out


def _backtest(tr: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The real-history back-test in brief: recommended mix vs today's over the whole period and recent years."""
    bt = tr.get("backtest") or {}
    fp = bt.get("full_period") or {}
    pl = fp.get("plans") or {}
    if not pl or "REC" not in pl or "CI" not in pl:
        return None

    def one(m):
        return {"annualised_return_percent": _p(m.get("annualised_return"), 2), "volatility_percent": _p(m.get("volatility")),
                "largest_fall_percent": _p(m.get("max_drawdown")), "sharpe": round((m.get("sharpe") or {}).get("sharpe") or 0, 2)}
    trail = {}
    for t in bt.get("trailing") or []:
        if t.get("available") and t["plan_id"] in ("REC", "CI"):
            trail.setdefault(f"last_{t['window_years']}_years", {})["recommended" if t["plan_id"] == "REC" else "today"] = \
                _p(t.get("annualised_return"), 1)
    return {"period": f"{fp.get('start')} to {fp.get('end')}", "note": bt.get("label"),
            "recommended": one(pl["REC"]), "today": one(pl["CI"]), "annualised_return_percent_recent": trail}


def tied_plans(tr: Dict[str, Any], limit: int = 8) -> List[Dict[str, Any]]:
    ev = tr["evaluator"]
    ids = [c for c, k in ev["checks"].items() if k.get("tied_with_best")]
    ids = sorted(ids, key=lambda c: -(ev["checks"][c].get("objective") or 0))[:limit]
    out = []
    for cid in ids:
        p = _plan(tr, cid)
        if not p:
            continue
        e = tr["engine"][cid]
        out.append({**{k: p[k] for k in ("id", "label", "retirement_choices", "risk_adjusted_spending_per_year",
                                         "fund_fees_percent", "volatility_percent", "equity_percent")},
                    "number_of_funds": len(p["mix_percent"]), "switching_cost": p["switching_cost"]["total"],
                    "guaranteed_income_at_70": _r((e.get("ss_by_age") or [0] * 50)[min(len(e.get("ss_by_age") or [0]) - 1,
                                                  70 - tr["inputs"]["persona"]["age"])]
                                                  + (e.get("pension_by_age") or [0] * 50)[min(len(e.get("pension_by_age") or [0]) - 1,
                                                  70 - tr["inputs"]["persona"]["age"])])})
    return out
