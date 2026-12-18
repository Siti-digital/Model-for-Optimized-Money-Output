"""Client personas: the reference couple (data/persona.json) plus the team's earlier test clients
(data/personas/*.json, written for the earlier engine and converted here on load).

Conversion of the earlier format ("options" block) to the current Persona fields:
  options.withdrawal_rule      fixed / constant_real -> spending_rule "fixed_real"; guardrails, four_percent,
                               variable_percentage, rmd_based -> the same spending rule
  options.advisory_fee_pi      -> advisory_fee (a new plan); options.advisory_fee_ci -> advisory_fee_current
  options.proposed_pi          -> proposed_account_weights (per account) and proposed_portfolio (household mix)
  options.risk_tolerance       -> risk_tolerance (sets risk aversion when there is no questionnaire level)
  options.liquidity_need_months, options.assumptions -> liquidity_need_months, notes
  options.vpw_real_rate        -> vpw_real_rate
  products_file                extra products the persona needs that are not in the catalogue (e.g. the client's
                               own fixed annuity in data/products_reference.json) are added to the universe
Settings the current engine does not have (e.g. policy.roth_convert_now_fraction) are listed in notes.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ID = "reference_couple"
RULE_MAP = {"fixed": "fixed_real", "constant_real": "fixed_real", "guardrails": "guardrails",
            "four_percent": "four_percent", "variable_percentage": "variable_percentage", "rmd_based": "rmd_based"}


def _files() -> Dict[str, Path]:
    out = {DEFAULT_ID: ROOT / "data" / "persona.json"}
    for f in sorted((ROOT / "data" / "personas").glob("*.json")):
        out[f.stem] = f
    return out


def convert(raw: Dict[str, Any]) -> Dict[str, Any]:
    """An earlier-format persona dict -> the current format (a no-op for current-format files)."""
    d = {k: v for k, v in raw.items() if k not in ("options", "products_file", "id")}
    opts = raw.get("options") or {}
    notes: List[str] = list(opts.get("assumptions") or [])
    if "withdrawal_rule" in opts:
        d["spending_rule"] = RULE_MAP.get(opts["withdrawal_rule"], "fixed_real")
    if "advisory_fee_pi" in opts:
        d["advisory_fee"] = float(opts["advisory_fee_pi"])
    if "advisory_fee_ci" in opts:
        d["advisory_fee_current"] = float(opts["advisory_fee_ci"])
    for k in ("risk_tolerance", "liquidity_need_months", "vpw_real_rate", "crra_gamma"):
        if k in opts:
            d[k] = opts[k]
    pi = opts.get("proposed_pi")
    if pi and pi.get("account_weights"):
        aw = {a: {p: float(w) for p, w in m.items()} for a, m in pi["account_weights"].items()}
        d["proposed_account_weights"] = aw
        totals: Dict[str, float] = {}
        for h in raw["current_portfolio"]:
            totals[h["account"]] = totals.get(h["account"], 0.0) + float(h["value"])
        # the household mix: proposed accounts at their new mix, the other accounts as they are
        agg: Dict[str, float] = {}
        for h in raw["current_portfolio"]:
            if h["account"] not in aw:
                agg[h["product_id"]] = agg.get(h["product_id"], 0.0) + float(h["value"])
        for a, m in aw.items():
            for p, w in m.items():
                agg[p] = agg.get(p, 0.0) + w * totals.get(a, 0.0)
        tot = sum(agg.values()) or 1.0
        d["proposed_portfolio"] = {p: v / tot for p, v in agg.items() if v > 0}
        notes.insert(0, pi.get("label", "Proposed portfolio"))
        for k, v in (pi.get("policy") or {}).items():
            notes.append(f"Earlier-engine setting not used by the current engine: {k} = {v}")
    if notes:
        d["notes"] = notes
    return d


def extra_products(raw: Dict[str, Any], have: set) -> List[Dict[str, Any]]:
    pf = raw.get("products_file")
    if not pf:
        return []
    path = ROOT / "data" / pf
    if not path.exists():
        return []
    own = json.loads(path.read_text())["products"]
    out = [p for p in own if p["id"] not in have]
    # A product the client holds or is proposed, whose id is also in the catalogue: the market view (expected
    # return, volatility, correlations) stays the catalogue's consensus, but the COSTS are the client's own contract
    # terms from this file (e.g. the problem statement's 1.00% Nasdaq fund, not the catalogue's 0.18% ETF).
    client_ids = _client_product_ids(raw)
    clash = [p for p in own if p["id"] in have and p["id"] in client_ids]
    if clash:
        from cma import load_universe
        cat = {q["id"]: q for q in load_universe()[0]}
        for p in clash:
            if p["id"] in cat and any(k in p and p[k] != cat[p["id"]].get(k) for k in COST_FIELDS):
                merged = dict(cat[p["id"]])
                merged.update({k: p[k] for k in COST_FIELDS if k in p})
                merged["cost_source"] = p.get("source", pf)
                out.append(merged)
    return out


COST_FIELDS = ("expense_ratio", "exit_charge", "surrender_schedule", "front_load", "load", "contract_year")


def _client_product_ids(raw: Dict[str, Any]) -> set:
    ids = {h.get("product_id") for h in raw.get("current_portfolio") or []}
    pi = (raw.get("options") or {}).get("proposed_pi") or {}
    for w in (pi.get("account_weights") or {}).values():
        ids |= set(w)
    ids |= set((pi.get("weights") or {}))
    for h in raw.get("proposed_portfolio") or []:
        ids.add(h.get("product_id"))
    return {i for i in ids if i}


def list_personas() -> List[Dict[str, Any]]:
    out = []
    for pid, f in _files().items():
        raw = json.loads(f.read_text())
        out.append({"id": pid, "name": raw.get("name", pid), "age": raw.get("age"), "state": raw.get("state"),
                    "note": raw.get("_note", ""), "has_proposal": bool((raw.get("options") or {}).get("proposed_pi"))
                    or bool(raw.get("proposed_portfolio"))})
    return out


def load(pid: Optional[str], catalogue_ids: set) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """(persona dict in the current format, products to add to the catalogue for it)."""
    files = _files()
    pid = pid or DEFAULT_ID
    if pid not in files:
        raise KeyError(f"unknown persona {pid!r}; available: {sorted(files)}")
    raw = json.loads(files[pid].read_text())
    d = convert(raw)
    d.pop("_note", None)
    d.pop("_step6_note", None)
    return d, extra_products(raw, catalogue_ids)
