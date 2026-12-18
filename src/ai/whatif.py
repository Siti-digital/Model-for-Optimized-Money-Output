"""What-ifs the AI may ask for: the engine scores them, the AI only reads the result.

Each what-if rebuilds the client and the products from the stored run, changes one thing, and scores the
recommended plan (changed), the recommended plan (as is) and today's plan on 1,000 fresh simulated futures, with
the same retirement choices, exact switching cost and risk-adjusted spending yardstick as the evaluator.

Kinds (the only ones the AI can request):
  keep_holding        {"product_id"}: keep today's share of that fund instead of selling it
  cap_fund            {"product_id", "max_percent"}: cap one fund, spread the rest over the others pro rata
  remove_product      {"product_id"}: drop one fund from the recommended mix, the rest scaled up pro rata
  shift               {"to_product_id", "percent", "from_product_id"?, "from": "all"|"stocks"|"bonds"}: move that
                      share of the whole portfolio into one product (e.g. 15% into a short-term bond fund), taken
                      pro rata from one fund, from the stock funds, from the bond funds, or from everything
  retirement_choice   any of {"ss_claim_age", "spouse_ss_claim_age", "db_election", "roth_conversion_bracket",
                      "withdrawal"}: change one retirement choice of the recommended plan
  spending            {"annual_spending"}: a different yearly spending need (today's dollars)
  retire_at           {"retirement_age"}
  scenario            any of {"inflation_mean_percent", "inflation_persistence", "equity_return_shift_percent",
                      "bond_return_shift_percent", "return_model", "ss_payable_percent", "ss_cut_year",
                      "crash_percent", "crash_age"}: a market or policy scenario for both plans
"""
from __future__ import annotations

import dataclasses
from functools import lru_cache
from typing import Any, Dict, Optional, Tuple

import numpy as np

KINDS = ("keep_holding", "cap_fund", "remove_product", "shift", "retirement_choice", "spending", "retire_at",
         "scenario")
N_PATHS = 1000
SEED = 4242
# what each kind takes: (required, optional). Anything else is refused, so a mistyped key cannot pass as
# "no change" and the model gets told what to send.
KEYS = {
    "keep_holding": ({"product_id"}, set()),
    "cap_fund": ({"product_id", "max_percent"}, set()),
    "remove_product": ({"product_id"}, set()),
    "shift": ({"to_product_id", "percent"}, {"from_product_id", "from"}),
    "retirement_choice": (set(), {"ss_claim_age", "spouse_ss_claim_age", "db_election", "roth_conversion_bracket",
                                  "withdrawal"}),
    "spending": ({"annual_spending"}, set()),
    "retire_at": ({"retirement_age"}, set()),
    "scenario": (set(), {"inflation_mean_percent", "return_model", "ss_payable_percent", "ss_cut_year",
                         "equity_return_shift_percent", "bond_return_shift_percent", "inflation_persistence",
                         "crash_percent", "crash_age"}),
}


def check_args(kind: str, a: Dict[str, Any]) -> Optional[str]:
    """An error message when the arguments do not fit the kind, else None."""
    need, opt = KEYS[kind]
    unknown = sorted(set(a) - need - opt)
    missing = sorted(need - set(a))
    if not unknown and not missing and (need or set(a) & opt):
        return None
    hint = f"{kind} takes " + ", ".join([*sorted(need), *(f"{k} (optional)" for k in sorted(opt))])
    if unknown:
        return f"unknown argument(s) {unknown} for {kind}. {hint}. Nothing was tested; call again with these keys."
    if missing:
        return f"missing {missing} for {kind}. {hint}."
    return f"no change given. {hint}."
RETURN_MODELS = ("normal", "student_t", "bootstrap", "garch", "heston", "regime", "merton", "t_copula")


@lru_cache(maxsize=2)
def _overrides():
    from cma import load_universe
    return load_universe()[1]


def _setup(tr):
    from engine import correlation_matrix
    from models import Candidate, Policy, persona_from_dict, product_from_dict
    pd = dict(tr["inputs"]["persona"])
    persona = persona_from_dict(pd)
    products = {p["id"]: product_from_dict(p) for p in tr["inputs"]["products"]}
    order = list(products)
    corr = correlation_matrix(products, order, _overrides())
    cand = {c["id"]: c for c in tr["optimizer"]["candidates"]}

    def to_cand(cid, weights=None, policy_changes=None, label=None):
        c = cand[cid]
        pol = dict(c["policy"])
        pol.pop("text", None)
        pol.update(policy_changes or {})
        policy = Policy(**{k: pol[k] for k in ("ss_claim_age", "spouse_ss_claim_age", "db_election",
                                               "roth_conversion_bracket", "withdrawal") if k in pol})
        w = weights if weights is not None else (persona.current_weights() if c["is_ci"] else c["weights"])
        return Candidate(label or c["label"], dict(w), policy, is_ci=c["is_ci"] and weights is None,
                         mix=label or c["label"])
    return persona, products, order, corr, to_cand


def _score(persona, products, order, corr, cands, crra, shocks=None) -> Dict[str, Dict[str, float]]:
    from engine import evaluate, market_shocks
    from evaluator import certainty_equivalent_spending
    from location import account_targets
    from pipeline_trace import _switch_specs
    sh = shocks if shocks is not None else market_shocks(persona, products, order, corr, N_PATHS, seed=SEED)
    sched = None
    if any(c.policy.withdrawal == "owl" for c in cands.values()):
        try:
            from owl_bridge import trad_schedule
            sched = trad_schedule(persona, products)
        except Exception:  # noqa: BLE001
            sched = None
    for c in cands.values():
        if not c.is_ci:
            c.account_weights = account_targets(c.weights, persona, products)
    specs = _switch_specs(persona, products, order, [c for c in cands.values() if not c.is_ci])
    out = {}
    for k, c in cands.items():
        r, paths = evaluate(persona, products, c, sh, order, corr,
                            trad_schedule=sched if c.policy.withdrawal == "owl" else None,
                            transition=None if c.is_ci else specs.get(c.mix))
        w = paths[:, r.extra["eval_t"]].astype(float)
        out[k] = {"risk_adjusted_spending": round(certainty_equivalent_spending(r, w, crra)),
                  "bad_case_wealth_at_90": round(float(np.quantile(w, 0.1))),
                  "median_wealth_at_90": round(float(np.median(w))),
                  "chance_money_lasts_percent": round(r.success_probability * 100, 1),
                  "switching_cost": round(r.switching_cost if c.is_ci else (specs.get(c.mix).tax_now + specs.get(c.mix).exit_now))}
    return out


def run(tr: Dict[str, Any], kind: str, args: Dict[str, Any]) -> Dict[str, Any]:
    if kind not in KINDS:
        return {"error": f"unknown what-if {kind!r}; allowed: {KINDS}"}
    bad = check_args(kind, dict(args or {}))
    if bad:
        return {"error": bad}
    persona, products, order, corr, to_cand = _setup(tr)
    crra = tr["evaluator"]["verdict"]["config"]["crra"]
    rec_id, ci_id = tr["recommendation"]["best_id"], tr["recommendation"]["ci_id"]
    rec_w = dict(next(c for c in tr["optimizer"]["candidates"] if c["id"] == rec_id)["weights"])
    cands = {"recommended": to_cand(rec_id), "current": to_cand(ci_id)}
    p2 = persona
    desc = ""
    a = dict(args or {})
    if kind == "keep_holding":
        pid = a.get("product_id")
        cur = persona.current_weights().get(pid, 0.0)
        if pid not in products or cur <= 0:
            return {"error": f"{pid} is not held today"}
        w = {k: v * (1 - cur) for k, v in rec_w.items() if k != pid}
        tot = sum(w.values()) or 1.0
        w = {k: v / tot * (1 - cur) for k, v in w.items()}
        w[pid] = cur
        cands["changed"] = to_cand(rec_id, weights=w, label=f"recommended, keeping {pid}")
        desc = f"Keep today's {cur:.0%} in {pid} and invest the rest as recommended"
    elif kind == "cap_fund":
        pid, cap = a.get("product_id"), float(a.get("max_percent", 20)) / 100
        if pid not in rec_w:
            return {"error": f"{pid} is not in the recommended mix"}
        w = dict(rec_w)
        excess = max(0.0, w[pid] - cap)
        w[pid] = min(w[pid], cap)
        rest = sum(v for k, v in w.items() if k != pid) or 1.0
        w = {k: (v + excess * v / rest if k != pid else v) for k, v in w.items()}
        cands["changed"] = to_cand(rec_id, weights=w, label=f"recommended, {pid} capped at {cap:.0%}")
        desc = f"Cap {pid} at {cap:.0%} of the portfolio"
    elif kind == "remove_product":
        pid = a.get("product_id")
        if pid not in rec_w or rec_w[pid] <= 0:
            return {"error": f"{pid} is not in the recommended mix: {sorted(k for k, v in rec_w.items() if v > 0)}"}
        rest = 1.0 - rec_w[pid]
        if rest <= 1e-9:
            return {"error": f"{pid} is the whole recommended mix"}
        w = {k: v / rest for k, v in rec_w.items() if k != pid}
        cands["changed"] = to_cand(rec_id, weights=w, label=f"recommended without {pid}")
        desc = f"Remove {pid} ({rec_w[pid]:.0%}) from the recommended mix"
    elif kind == "shift":
        to, share = a.get("to_product_id"), float(a.get("percent", 10)) / 100
        if to not in products:
            return {"error": f"{to} is not in the product catalogue"}
        if not 0 < share <= 1:
            return {"error": "percent must be between 0 and 100"}
        src = a.get("from_product_id")
        group = a.get("from", "all")
        def is_stock(k):
            return products[k].asset_class == "equity"
        if src:
            pool = {src: rec_w.get(src, 0.0)}
        elif group == "stocks":
            pool = {k: v for k, v in rec_w.items() if k != to and is_stock(k)}
        elif group == "bonds":
            pool = {k: v for k, v in rec_w.items() if k != to and products[k].asset_class == "bond"}
        else:
            pool = {k: v for k, v in rec_w.items() if k != to}
        avail = sum(pool.values())
        if avail <= 1e-9:
            return {"error": "nothing to move from: " + (src or group)}
        take = min(share, avail)
        w = dict(rec_w)
        for k, v in pool.items():
            w[k] = v - take * v / avail
        w[to] = w.get(to, 0.0) + take
        w = {k: v for k, v in w.items() if v > 1e-9}
        cands["changed"] = to_cand(rec_id, weights=w, label=f"recommended, {take:.0%} moved to {to}")
        desc = f"Move {take:.0%} of the portfolio into {to}" + (f" from {src}" if src else f" (from {group})")
    elif kind == "retirement_choice":
        allowed = {k: a[k] for k in ("ss_claim_age", "spouse_ss_claim_age", "db_election", "roth_conversion_bracket",
                                     "withdrawal") if k in a}
        if "roth_conversion_bracket" in allowed and allowed["roth_conversion_bracket"] not in (None, 0.12, 0.22, 0.24):
            return {"error": "roth_conversion_bracket must be null, 0.12, 0.22 or 0.24"}
        if "ss_claim_age" in allowed and not 62 <= int(allowed["ss_claim_age"]) <= 70:
            return {"error": "claim ages are 62 to 70"}
        cands["changed"] = to_cand(rec_id, weights=rec_w, policy_changes=allowed, label="recommended, changed choice")
        desc = "Change " + ", ".join(f"{k} to {v}" for k, v in allowed.items())
    elif kind == "spending":
        p2 = dataclasses.replace(persona, annual_spending_real=float(a.get("annual_spending", persona.annual_spending_real)))
        desc = f"Spend ${p2.annual_spending_real:,.0f} a year"
    elif kind == "retire_at":
        ra = int(a.get("retirement_age", persona.retirement_age))
        if not persona.age <= ra <= 75:
            return {"error": "retirement age out of range"}
        p2 = dataclasses.replace(persona, retirement_age=ra)
        desc = f"Retire at {ra}"
    elif kind == "scenario":
        return scenario(tr, a)
    res = _score(p2, products, order, corr, cands, crra)
    base = res["recommended"]["risk_adjusted_spending"]
    changed_w = None
    if "changed" in cands:
        changed_w = {k: round(float(v), 4) for k, v in cands["changed"].weights.items() if v > 1e-4}
    return {"what_if": desc, "kind": kind, "args": a, "n_futures": N_PATHS, "results": res,
            "changed_weights": changed_w,
            "recommended_weights": {k: round(float(v), 4) for k, v in rec_w.items() if v > 1e-4},
            "changed_vs_recommended_percent": (round((res["changed"]["risk_adjusted_spending"] / base - 1) * 100, 1)
                                               if "changed" in res and base else None),
            "recommended_vs_current_percent": round((base / max(res["current"]["risk_adjusted_spending"], 1) - 1) * 100, 1)}


def scenario(tr: Dict[str, Any], a: Dict[str, Any]) -> Dict[str, Any]:
    """A market or policy scenario for the recommended plan and today's plan."""
    from engine import market_shocks
    persona, products, order, corr, to_cand = _setup(tr)
    crra = tr["evaluator"]["verdict"]["config"]["crra"]
    rec_id, ci_id = tr["recommendation"]["best_id"], tr["recommendation"]["ci_id"]
    p2 = persona
    notes = []
    if "inflation_mean_percent" in a:
        p2 = dataclasses.replace(p2, inflation=float(a["inflation_mean_percent"]) / 100)
        notes.append(f"inflation averaging {p2.inflation:.1%}")
    if a.get("return_model") in RETURN_MODELS:
        p2 = dataclasses.replace(p2, return_distribution=a["return_model"])
        notes.append(f"return model {a['return_model']}")
    if "ss_payable_percent" in a:
        p2 = dataclasses.replace(p2, ss_payable={"year": int(a.get("ss_cut_year", 2034)),
                                                 "payable": float(a["ss_payable_percent"]) / 100})
        notes.append(f"Social Security {a['ss_payable_percent']}% payable from {int(a.get('ss_cut_year', 2034))}")
    prods = products
    eq_s, bd_s = float(a.get("equity_return_shift_percent", 0)) / 100, float(a.get("bond_return_shift_percent", 0)) / 100
    if eq_s or bd_s:
        prods = {k: dataclasses.replace(v, expected_return=v.expected_return + (
            eq_s if v.asset_class in ("equity", "balanced") else bd_s if v.asset_class == "bond" else 0.0))
            for k, v in products.items()}
        notes.append(f"expected returns {eq_s:+.1%} on stocks, {bd_s:+.1%} on bonds")
    phi = a.get("inflation_persistence")
    if phi is not None:
        import engine
        vol, _ = engine.inflation_params()
        engine._INFLATION = (vol, float(min(0.95, max(0.0, phi))))
        notes.append(f"inflation persistence {float(phi):.2f}")
    sh = market_shocks(p2, prods, order, corr, N_PATHS, seed=SEED)
    crash = a.get("crash_percent")
    if crash:
        t0 = max(0, int(a.get("crash_age", p2.retirement_age)) - p2.age)
        if t0 < sh.shape[1]:
            mu = np.array([prods[x].expected_return for x in order])
            sig = np.array([prods[x].volatility for x in order])
            eq = np.array([prods[x].asset_class in ("equity", "balanced") for x in order])
            target = np.where(eq, -abs(float(crash)) / 100, mu)
            sh[:, t0, :len(order)] = np.where((sig > 0) & eq, (target - mu) / np.where(sig > 0, sig, 1), sh[:, t0, :len(order)])
            notes.append(f"stocks fall {abs(float(crash)):.0f}% in the year the client turns {int(a.get('crash_age', p2.retirement_age))}")
    try:
        res = _score(p2, prods, order, corr, {"recommended": to_cand(rec_id), "current": to_cand(ci_id)}, crra, sh)
    finally:
        if phi is not None:
            import engine
            engine._INFLATION = None
    base = res["recommended"]["risk_adjusted_spending"]
    return {"what_if": "; ".join(notes) or "base case", "kind": "scenario", "args": a, "n_futures": N_PATHS,
            "results": res,
            "recommended_vs_current_percent": round((base / max(res["current"]["risk_adjusted_spending"], 1) - 1) * 100, 1)}
