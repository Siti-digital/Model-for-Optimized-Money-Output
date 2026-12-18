"""Independent evaluation of the engine's proposed portfolios (PIs). Separate from production code: it only calls the
public pipeline (pipeline_trace.build_trace) and reads its output; nothing here changes the engine.

Two kinds of test case:
  A. Reference cases with an independent professional answer: the three hypothetical households of the Boston College
     Center for Retirement Research advisor survey (Aubry and Yin, WP 2025-10 / IB 25-19, 2025: 400 advisors, Greenwald
     Research 2024). Inputs are taken word for word from the survey questions (Appendix B); the reference is the
     distribution of advisors' recommended stock share (Table 1: mean and standard deviation) and the Morningstar
     Lifetime Allocation Index glide path at 65 that the paper cites (moderate 48%, conservative 32%).
  B. Stress cases without a reference answer (concentrated, undiversified, already-diversified, already-optimal,
     high-risk, low-risk, small and large, different risk profiles, a legacy annuity, a restricted universe), judged
     by independent metrics and a structured review.

Independent metrics (not the engine's own scores): asset-class exposures from product metadata, concentration
(effective number of holdings, largest position), turnover, fund fees, expected return and volatility from the
forecast data by plain formula, REAL monthly history of both portfolios (return, volatility, worst fall, Sharpe) on
the longest common window, and an independent re-check of the client's constraints.

    python evaluation/run_evaluation.py [--paths 1000] [--cases A1,B3,...] [--no-llm]
Writes evaluation/results/<case>.json and evaluation/results/summary.json.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import sys
import time
from dataclasses import asdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
OUT = ROOT / "evaluation" / "results"

import personas as pz  # noqa: E402
import pipeline_trace as pt  # noqa: E402
from cma import load_universe  # noqa: E402
from risk import PROFILES  # noqa: E402

SPLIT = {"taxable": 0.30, "trad_401k": 0.45, "trad_ira": 0.15, "roth": 0.10}
CRR = {  # Aubry and Yin (2025), Table 1 and the Morningstar comparison in the text
    "baseline": {"mean": 0.48, "sd": 0.18, "no_stocks_share": 0.01, "morningstar": 0.48},
    "low_risk": {"mean": 0.30, "sd": 0.19, "no_stocks_share": 0.08, "morningstar": 0.32},
    "pension": {"mean": 0.44, "sd": 0.20, "no_stocks_share": 0.02, "morningstar": None},
}


# ---------------------------------------------------------------- cases

def holdings(weights, total, basis=0.75, split=SPLIT):
    out = []
    for a, sh in split.items():
        for p, w in weights.items():
            v = round(total * sh * w, 2)
            if v > 0:
                out.append({"product_id": p, "value": v, "cost_basis": round(v * (basis if a == "taxable" else 1.0), 2),
                            "account": a})
    return out


def limits(level):
    _, name, band, eq, (c, g, s) = PROFILES[level - 1]
    return {"risk_answers": None, "risk_level": level, "min_volatility": band[0], "max_volatility": band[1],
            "equity_min": eq[0], "equity_max": eq[1], "max_commodity_weight": c, "max_gold_weight": g,
            "max_single_commodity_weight": s}, name


def crr_persona(kind, level=3):
    """The survey's hypothetical couple, word for word (Appendix B), in the engine's terms."""
    d, _ = pz.load(None, set())
    lim, _ = limits(level)
    assets = 275_000.0 if kind == "pension" else 350_000.0
    d.update({"name": f"CRR survey couple ({kind})", "age": 65, "retirement_age": 65, "horizon_age": 95,
              "annual_spending_real": 4_500 * 12, "state": "TX", "state_tax_rate": 0.0, "filing_status": "married_joint",
              "annual_income": 0, "annual_401k_contribution": 0, "employer_match": 0,
              # $2,000 a month of Social Security, already being received: claimed at 64 (so it is fixed)
              # $2,000 a month combined (the survey's figure), split 2:1 between the spouses
              "social_security_fra_benefit": 16_000, "ss_claim_age": 64,
              "spouse": {"age": 65, "social_security_fra_benefit": 8_000, "ss_claim_age": 64, "sex": "unisex"},
              "db_pension": ({"annual_benefit": 12_000, "start_age": 64, "lump_sum": 0, "cola": False}
                             if kind == "pension" else None),
              "heir_tax_rate": 0.0, "notes": ["Built from the CRR advisor survey's hypothetical client; home equity "
                                              "($500,000) is outside the investable assets and not modelled."],
              # investable assets in cash, half taxable (no gains) and half in an IRA: no switching tax
              "current_portfolio": [{"product_id": "CASH", "value": assets / 2, "cost_basis": assets / 2, "account": "taxable"},
                                    {"product_id": "CASH", "value": assets / 2, "cost_basis": assets / 2, "account": "trad_ira"}]})
    d.update(lim)
    d.pop("proposed_portfolio", None)
    return d


def base_persona(level=None, total=700_000.0, weights=None, basis=0.75, split=SPLIT):
    d, _ = pz.load(None, set())
    if level:
        lim, _ = limits(level)
        d.update(lim)
    if weights:
        d["current_portfolio"] = holdings(weights, total, basis, split)
    return d


def house_weights(level=3):
    for m in json.loads((ROOT / "data" / "house_models.json").read_text())["models"]:
        if m["level"] == level:
            return {k: float(v) for k, v in m["weights"].items()}
    raise KeyError(level)


CORE_UNIVERSE = ["EQ", "INTL", "EM", "BND", "TIPS", "CASH", "SHORT", "MUNI"]


def cases():
    out = [
        ("A1", "reference", "CRR baseline: 65-year-old couple, moderate risk, $350k", crr_persona("baseline"), "baseline", None),
        ("A2", "reference", "CRR low risk tolerance (as profile level 1, conservative)", crr_persona("low_risk", 1), "low_risk", None),
        ("A3", "reference", "CRR low risk tolerance (as profile level 2, moderately conservative)", crr_persona("low_risk", 2), "low_risk", None),
        ("A4", "reference", "CRR with a $1,000/month pension, $275k", crr_persona("pension"), "pension", None),
        ("B0", "stress", "Reference couple's own holdings (EQ/BD/VA)", base_persona(), None, None),
        ("B1", "stress", "Concentrated: 70% Apple stock with large gains", base_persona(weights={"STK_AAPL": 0.7, "CASH": 0.3}, basis=0.2), None, None),
        ("B2", "stress", "Undiversified: 100% technology sector fund", base_persona(weights={"XLK": 1.0}), None, None),
        ("B3", "stress", "Already diversified: the house model for the client's level", base_persona(weights=house_weights(3), basis=0.95), None, None),
        ("B4", "stress", "Already optimal: the engine's own previous recommendation as the starting point", None, None, "own_pi"),
        ("B5", "stress", "High risk for a moderate client: EQ/EM/small caps/bitcoin", base_persona(weights={"EQ": 0.5, "EM": 0.25, "SML": 0.15, "BTC": 0.10}), None, None),
        ("B6", "stress", "Very low risk: all cash and CDs", base_persona(weights={"CASH": 0.6, "CD5": 0.4}, basis=1.0), None, None),
        ("B7", "stress", "Small account: $100k in 60/40", base_persona(total=100_000.0, weights={"EQ": 0.6, "BND": 0.4}), None, None),
        ("B8", "stress", "Large account: $3M in 60/40", base_persona(total=3_000_000.0, weights={"EQ": 0.6, "BND": 0.4}), None, None),
        ("B9", "stress", "Conservative client (level 1) holding 60/40", base_persona(level=1, weights={"EQ": 0.6, "BND": 0.4}), None, None),
        ("B10", "stress", "Aggressive client (level 5) holding 60/40", base_persona(level=5, weights={"EQ": 0.6, "BND": 0.4}), None, None),
        ("B11", "stress", "Restricted universe: 8 core funds only", base_persona(weights={"EQ": 0.6, "BND": 0.4}), None, "core_universe"),
    ]
    return out


# ---------------------------------------------------------------- independent metrics

def equity_share(w, products):
    return sum(v * (1.0 if products[p].asset_class == "equity" else 0.6 if products[p].asset_class == "balanced" else 0.0)
               for p, v in w.items())


def buckets(w, products):
    b = {}
    for p, v in w.items():
        k = products[p].category or products[p].asset_class
        b[k] = b.get(k, 0.0) + v
    return {k: round(v, 4) for k, v in sorted(b.items(), key=lambda kv: -kv[1])}


def history(w, raw):
    """Real monthly history of a fixed mix (monthly rebalanced, gross of tax, net of fund fees) on the longest common
    window of its funds (saved price histories with documented proxies)."""
    from backtest.data import common_months, product_returns
    series, fee_in_history = {}, {}
    for p in w:
        if w[p] <= 0:
            continue
        r, pv = product_returns(raw[p])
        # fund prices are already net of the fund's own expense ratio; charge it only on proxy or blended histories
        src = pv.get("source", "")
        fee_in_history[p] = not (src.startswith("proxy") or src.startswith("blend"))
        if not r and (raw[p].get("volatility") or 0) == 0:
            continue  # contractual product without a series: handled below as its rate
        series[p] = r
    months = common_months([s for s in series.values() if s])
    if len(months) < 36:
        return None
    rets = []
    for m in months:
        x = 0.0
        for p, v in w.items():
            if v <= 0:
                continue
            er = 0.0 if fee_in_history.get(p) else (raw[p].get("expense_ratio") or 0.0) / 12
            if p in series and series[p]:
                x += v * (series[p][m] - er)
            else:
                x += v * ((1 + float(raw[p].get("expected_return") or 0.0)) ** (1 / 12) - 1)
        rets.append(x)
    r = np.array(rets)
    v = np.cumprod(1 + r)
    dd = float((v / np.maximum.accumulate(v) - 1).min())
    ann = float(v[-1] ** (12 / len(r)) - 1)
    vol = float(r.std(ddof=1) * math.sqrt(12))
    worst12 = float(min(np.prod(1 + r[i:i + 12]) - 1 for i in range(len(r) - 11)))
    return {"start": months[0], "end": months[-1], "months": len(months), "annual_return": ann, "volatility": vol,
            "max_drawdown": dd, "worst_12m": worst12, "return_per_vol": ann / vol if vol else None}


def forecast(w, products, order, corr):
    x = np.array([w.get(p, 0.0) for p in order])
    mu = np.array([products[p].expected_return - products[p].expense_ratio for p in order])
    s = np.array([products[p].volatility for p in order])
    return {"expected_return": float(x @ mu), "volatility": float(math.sqrt(max(0.0, x @ (np.outer(s, s) * corr) @ x)))}


def metrics(w, products, order, corr, raw):
    ws = {k: v for k, v in w.items() if v > 1e-9}
    hh = sum(v * v for v in ws.values())
    return {"equity_share": equity_share(ws, products), "buckets": buckets(ws, products),
            "n_funds": sum(1 for v in ws.values() if v >= 0.005), "effective_n": 1 / hh if hh else 0,
            "largest_position": max(ws.items(), key=lambda kv: kv[1]) if ws else None,
            "fund_fee": sum(v * products[p].expense_ratio for p, v in ws.items()),
            "forecast": forecast(ws, products, order, corr), "history": history(ws, raw)}


def compliance(w, persona, products, order, corr):
    eq = equity_share(w, products)
    vol = forecast(w, products, order, corr)["volatility"]
    com = sum(v for p, v in w.items() if products[p].is_commodity)
    gold = sum(v for p, v in w.items() if products[p].asset_class == "gold")
    return {"equity_in_range": persona.equity_min - 1e-6 <= eq <= persona.equity_max + 1e-6,
            "volatility_under_cap": vol <= persona.max_volatility + 1e-6,
            "commodities_under_cap": com <= persona.max_commodity_weight + 1e-6,
            "gold_under_cap": gold <= persona.max_gold_weight + 1e-6}


def weight_distance(a, b):
    keys = set(a) | set(b)
    d = np.array([a.get(k, 0.0) - b.get(k, 0.0) for k in keys])
    return {"mae": float(np.abs(d).mean()), "rmse": float(math.sqrt((d ** 2).mean())), "tvd": float(0.5 * np.abs(d).sum())}


# ---------------------------------------------------------------- run

def engine_backtest(tr):
    """The engine's own history test for the recommendation: rolling windows (share of windows where it beat today's
    portfolio, median annual return of each) and the full-period Sharpe comparison."""
    bt = tr.get("backtest") or {}
    out = {"windows": []}
    roll = bt.get("rolling") or []
    for y in sorted({r["window_years"] for r in roll}):
        rec = next((r for r in roll if r["plan_id"] == "REC" and r["window_years"] == y), None)
        ci = next((r for r in roll if r["plan_id"] == "CI" and r["window_years"] == y), None)
        if rec and ci:
            out["windows"].append({"years": y, "n": rec["n_windows"], "share_beating_current": rec.get("share_beating_ci"),
                                   "median_rec": rec["annualised_median"], "median_current": ci["annualised_median"],
                                   "worst_drawdown_rec": rec["max_drawdown_worst"],
                                   "worst_drawdown_current": ci["max_drawdown_worst"]})
    st = (bt.get("full_period") or {}).get("sharpe_test")
    if st:
        out["sharpe"] = {k: st.get(k) for k in ("sharpe_recommended", "sharpe_current", "difference", "p_value",
                                                "significant_at_10pct", "months")}
    return out


def gain_split(tr):
    """Split the claimed gain (risk-adjusted spending, recommended vs today's plan) into the part that keeping today's
    investments with the best new retirement choices already gives, and the rest (the change of investments)."""
    g = tr["evaluator"]["verdict"].get("gain_split")
    if g and g.get("from_retirement_choices") is not None:  # the engine's own split (since the improvement plan)
        ces = tr["evaluator"]["verdict"]["ces"]
        ci_ce = ces.get(tr["recommendation"]["ci_id"])
        return {"ce_today": ci_ce, "total_gain": g["total"], "from_retirement_choices": g["from_retirement_choices"],
                "from_investments": g["from_investments"],
                "share_from_investments": (g["from_investments"] / g["total"]) if g["total"] else None,
                "keep_investments_feasible": g.get("keep_investments_feasible"),
                "keep_investments_why_not": g.get("keep_investments_why_not")}
    from recommendation import alternatives
    rows = {r["role"]: r for r in alternatives(tr, limit=12)}
    rec, ci, keep = rows.get("recommended"), rows.get("keep today's plan"), rows.get("keep investments, change retirement choices")
    if not (rec and ci and rec.get("ce") and ci.get("ce")):
        return None
    total = rec["ce"] - ci["ce"]
    choices = (keep["ce"] - ci["ce"]) if keep and keep.get("ce") is not None else None
    return {"ce_recommended": rec["ce"], "ce_today": ci["ce"], "ce_today_investments_new_choices": keep and keep.get("ce"),
            "total_gain": total, "from_retirement_choices": choices,
            "from_investments": (total - choices) if choices is not None else None,
            "share_from_investments": ((total - choices) / total) if (choices is not None and total) else None,
            "keep_investments_feasible": keep and keep.get("feasible"), "keep_investments_why_not": keep and keep.get("why_not")}


def run_case(cid, group, desc, pdict, ref, special, items, ov, mk, n_paths, own_pi=None, seed=42):
    from engine import correlation_matrix
    raw_items = items
    if special == "own_pi":
        pdict = base_persona(weights=own_pi)
    if special == "core_universe":
        keep = set(CORE_UNIVERSE) | {h["product_id"] for h in pdict["current_portfolio"]}
        raw_items = [p for p in items if p["id"] in keep]
    products = pt.products_from_list(raw_items)
    persona = pt.persona_from_dict(copy.deepcopy(pdict))
    t0 = time.time()
    crash = None
    try:
        tr = pt.build_trace(persona, products, n_paths=n_paths, correlations=ov, market=mk, seed=seed)
    except RuntimeError as e:
        # Finding F1: the engine raises instead of answering when Owl's withdrawal plan is infeasible (spending
        # above what the assets support). Record it, then re-run with that one withdrawal strategy excluded, through
        # the client input the API already accepts (withdrawal_options); nothing in the engine is changed.
        if "Owl" not in str(e):
            raise
        crash = str(e)
        pdict = copy.deepcopy(pdict)
        pdict["withdrawal_options"] = ["taxable_first", "bracket_12", "bracket_22"]
        persona = pt.persona_from_dict(copy.deepcopy(pdict))
        tr = pt.build_trace(persona, products, n_paths=n_paths, correlations=ov, market=mk, seed=seed)
    secs = time.time() - t0
    order = list(products)
    corr = correlation_matrix(products, order, ov)
    raw = {p["id"]: p for p in raw_items}
    rec = tr["recommendation"]
    v = tr["evaluator"]["verdict"]
    best = next(c for c in tr["optimizer"]["candidates"] if c["id"] == rec["best_id"])
    p_after = pt.persona_from_dict(copy.deepcopy(pdict))
    from risk import apply_risk_profile
    apply_risk_profile(p_after)
    ci_w = persona.current_weights()
    pi_w = ci_w if best["is_ci"] else best["weights"]
    out = {
        "case": cid, "group": group, "description": desc, "seconds": round(secs), "engine_crash": crash, "seed": seed,
        "owl_dropped": tr["optimizer"].get("owl_dropped"), "gain_split": gain_split(tr),
        "client": {"age": persona.age, "retirement_age": persona.retirement_age, "spending": persona.annual_spending_real,
                   "total": persona.total_value, "risk_level": p_after.risk_level,
                   "equity_range": [p_after.equity_min, p_after.equity_max], "volatility_cap": p_after.max_volatility},
        "engine": {"verdict": v["verdict"], "recommended": best["label"], "retirement_choices": best["policy"]["text"],
                   "ce_gain_vs_current": v["ces_gain_vs_ci"] / max(v["ces"].get(rec["ci_id"], 1) or 1, 1),
                   "switching_cost": tr["engine"][rec["best_id"]]["switch"]["total"],
                   "success": tr["engine"][rec["best_id"]]["success_probability"],
                   "success_current": tr["engine"][rec["ci_id"]]["success_probability"],
                   "n_tied": v.get("n_tied"), "reason": v["reason"], "scope": v.get("scope"),
                   "risk_fit_volatility": (v.get("risk_fit") or {}).get("target_volatility"),
                   "tie_break": v["config"].get("tie_break"),
                   "gain_range_across_forecasts": (tr["evaluator"].get("recommendation_stability") or {}).get("gain_vs_current"),
                   "history": engine_backtest(tr),
                   "glide": best["label"].startswith("Glide")},
        "ci": {"weights": ci_w, **metrics(ci_w, products, order, corr, raw)},
        "pi": {"weights": pi_w, **metrics(pi_w, products, order, corr, raw)},
        "turnover": 0.5 * sum(abs(pi_w.get(k, 0) - ci_w.get(k, 0)) for k in set(pi_w) | set(ci_w)),
        "pi_compliance": compliance(pi_w, p_after, products, order, corr),
        "ci_compliance": compliance(ci_w, p_after, products, order, corr),
    }
    if ref:
        r = CRR[ref]
        eq = out["pi"]["equity_share"]
        z = (eq - r["mean"]) / r["sd"]
        out["reference"] = {"source": "CRR advisor survey 2025 (400 advisors), Table 1", **r,
                            "engine_equity": eq, "difference": eq - r["mean"], "z": z,
                            "advisor_percentile_normal": 0.5 * (1 + math.erf(z / math.sqrt(2))),
                            "within_1sd": abs(z) <= 1.0,
                            "vs_morningstar": (eq - r["morningstar"]) if r["morningstar"] is not None else None,
                            "two_bucket_tvd": abs(eq - r["mean"])}
    return out, tr


def llm_review(case):
    """A structured review by the local model (a separate process from the engine, which is not an LLM)."""
    sys.path.insert(0, str(ROOT / "src"))
    from ai import llm
    payload = {k: case[k] for k in ("description", "client", "engine", "turnover", "pi_compliance")}
    for side in ("ci", "pi"):
        c = case[side]
        payload[side] = {"weights_percent": {k: round(v * 100, 1) for k, v in sorted(c["weights"].items(), key=lambda kv: -kv[1]) if v >= 0.005},
                         "equity_share_percent": round(c["equity_share"] * 100, 1), "effective_n": round(c["effective_n"], 1),
                         "fund_fee_percent": round(c["fund_fee"] * 100, 2), "buckets_percent": {k: round(v * 100, 1) for k, v in c["buckets"].items()},
                         "forecast": {k: round(v * 100, 2) for k, v in c["forecast"].items()},
                         "history": {k: (round(v * 100, 2) if isinstance(v, float) else v) for k, v in (c["history"] or {}).items()}}
    msgs = [{"role": "system", "content": "You are an independent investment committee reviewer at a large US broker-dealer. "
             "You review a proposed portfolio (PI) produced by an automated engine for a client moving from a current "
             "portfolio (CI). Judge it on evidence in the data only; be critical; do not approve by default. Reply JSON only."},
            {"role": "user", "content": "CASE DATA:\n" + json.dumps(payload, default=str) + """

Score 1 (poor) to 5 (excellent), each with a specific reason citing the data:
suitability (risk level, equity share, volatility against the client's profile and situation), diversification,
concentration_risk (5 = no concentration problems), transition (is the change necessary and worth its cost; 5 = well
judged, including keeping the portfolio when that is right), risk_return (expected and historical risk/return of PI
against CI), overall. Then list specific weaknesses or questionable allocations.
JSON: {"scores": {"suitability": {"score": n, "reason": "..."}, "diversification": {...}, "concentration_risk": {...},
"transition": {...}, "risk_return": {...}, "overall": {...}}, "weaknesses": ["..."], "verdict": "approve|approve_with_changes|reject"}"""}]
    try:
        return llm.chat_json(msgs, max_tokens=1400)
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--paths", type=int, default=1000)
    ap.add_argument("--cases", default="")
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--llm-only", action="store_true", help="add the structured review to saved results only")
    ap.add_argument("--seed", type=int, default=42, help="simulation seed; results go to results/seed<N>/ if not 42")
    a = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    if a.llm_only:
        for cid, *_ in cases():
            f = OUT / f"{cid}.json"
            if not f.exists() or (a.cases and cid not in a.cases.split(",")):
                continue
            res = json.loads(f.read_text())
            if "error" in res:
                continue
            t0 = time.time()
            res["llm_review"] = llm_review(res)
            f.write_text(json.dumps(res, indent=1, default=float))
            r = res["llm_review"]
            print(cid, r.get("verdict"), {k: v.get("score") for k, v in (r.get("scores") or {}).items()},
                  f"{time.time() - t0:.0f}s", r.get("error", ""), flush=True)
        return
    items, ov, mk = load_universe()
    want = set(filter(None, a.cases.split(",")))
    out_dir = OUT if a.seed == 42 else OUT / f"seed{a.seed}"
    out_dir.mkdir(parents=True, exist_ok=True)
    own_pi = None
    done = []
    for cid, group, desc, pdict, ref, special in cases():
        if want and cid not in want:
            continue
        if special == "own_pi":
            b0 = OUT / "B0.json"
            if not b0.exists():
                print("B4 needs B0 first; skipping")
                continue
            own_pi = json.loads(b0.read_text())["pi"]["weights"]
        try:
            res, tr = run_case(cid, group, desc, pdict, ref, special, items, ov, mk, a.paths, own_pi, seed=a.seed)
        except Exception as e:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            res = {"case": cid, "description": desc, "error": f"{type(e).__name__}: {e}"}
        if "error" not in res and not a.no_llm:
            res["llm_review"] = llm_review(res)
        (out_dir / f"{cid}.json").write_text(json.dumps(res, indent=1, default=float))
        done.append(res)
        e = res.get("engine", {})
        print(f"{cid:4s} {desc[:62]:62s} {e.get('verdict', 'ERROR'):20s} eq {res.get('ci', {}).get('equity_share', 0):.0%}->"
              f"{res.get('pi', {}).get('equity_share', 0):.0%} turnover {res.get('turnover', 0):.0%} gain "
              f"{e.get('ce_gain_vs_current', 0):+.1%} ({res.get('seconds')}s)", flush=True)
    print("done:", len(done))


if __name__ == "__main__":
    main()
