"""Persona files (data/persona.json and data/personas/*.json) and the CI / proposed-PI candidates they define.

A persona file may name its product universe ("products_file", default products.json) and give, under
"options", a client proposal ("proposed_pi": per-account target mixes + policy) and advisory fees.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from models import ACCOUNTS, Candidate, Persona, Policy, Product, persona_from_dict, persona_options, product_from_dict
from optimizer import base_policy

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PERSONA_DIR = DATA / "personas"


def persona_files() -> Dict[str, Path]:
    out = {"default": DATA / "persona.json"}
    for p in sorted(PERSONA_DIR.glob("*.json")):
        out[json.loads(p.read_text()).get("id", p.stem)] = p
    return out


def load_raw(pid: str) -> Dict[str, Any]:
    files = persona_files()
    if pid not in files:
        raise KeyError(f"unknown persona {pid!r}; choose from {sorted(files)}")
    return json.loads(files[pid].read_text())


def products_for(raw: Dict[str, Any]) -> Tuple[List[dict], List[list]]:
    pf = json.loads((DATA / raw.get("products_file", "products.json")).read_text())
    return pf["products"], pf.get("correlation_overrides", [])


def load(pid: str) -> Tuple[Persona, Dict[str, Product], List[list], Dict[str, Any]]:
    raw = load_raw(pid)
    items, corr = products_for(raw)
    used = {h["product_id"] for h in raw["current_portfolio"]}
    for acct in ((raw.get("options") or {}).get("proposed_pi") or {}).get("account_weights", {}).values():
        used |= set(acct)
    products = {p["id"]: product_from_dict(p) for p in items}
    if raw.get("products_file", "products.json") != "products.json":
        products = {k: v for k, v in products.items() if k in used}  # keep the optimizer grid small
    return persona_from_dict(raw), products, corr, raw


def list_personas() -> List[Dict[str, Any]]:
    out = []
    for pid, path in persona_files().items():
        raw = json.loads(path.read_text())
        items, corr = products_for(raw)
        persona = {k: v for k, v in raw.items() if not k.startswith("_")}
        out.append({"id": pid, "name": raw.get("name"), "note": raw.get("_note", ""), "persona": persona,
                    "products": items, "correlations": corr,
                    "has_proposal": bool((raw.get("options") or {}).get("proposed_pi"))})
    return out


def ci_candidate(persona: Persona) -> Candidate:
    fee = float(persona_options(persona).get("advisory_fee_ci", 0.0) or 0.0)
    return Candidate("Current (CI)", persona.current_weights(), base_policy(persona), is_ci=True,
                     advisory_fees={a: fee for a in ACCOUNTS} if fee else None)


def proposed_candidate(persona: Persona) -> Optional[Candidate]:
    """The client's / advisor's proposed PI from persona options, or None when there is no proposal."""
    opts = persona_options(persona)
    spec = opts.get("proposed_pi")
    if not spec:
        return None
    aw = {a: dict(m) for a, m in (spec.get("account_weights") or {}).items()}
    totals = persona.account_totals()
    agg: Dict[str, float] = {}
    tot = persona.total_value or 1.0
    for a in ACCOUNTS:
        mix = aw.get(a) or persona.account_mix(a)
        for p, w in mix.items():
            agg[p] = agg.get(p, 0.0) + w * totals[a] / tot
    pol_kw = dict(spec.get("policy") or {})
    pol = Policy(ss_claim_age=pol_kw.pop("ss_claim_age", persona.ss_claim_age), **pol_kw)
    if pol.roth_convert_now_fraction and totals["trad_ira"] > 0 and "roth" not in aw:
        aw["roth"] = aw.get("trad_ira") or persona.account_mix("trad_ira")
    fee_pi = float(opts.get("advisory_fee_pi", 0.0) or 0.0)
    fees = {a: fee_pi for a in aw} if fee_pi else None
    return Candidate(spec.get("label", "Proposed (PI)"), {p: w for p, w in agg.items() if w > 1e-9}, pol,
                     account_weights=aw, advisory_fees=fees, stage="P")
