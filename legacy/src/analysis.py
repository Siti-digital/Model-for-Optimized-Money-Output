"""Full analysis for one persona: trace + cross-model verdict + back-test + risk + provenance.

Memory: only the CI, the top-5 ranked candidates, the MILP candidate and the client's proposal are scored
across the scenario models (not the whole grid).
"""
from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

import risk
import snapshots as snap
from backtest import run_backtest
from decision import decide
from engine import evaluate, make_shocks
from models import Candidate, Persona, Product
from personas import ci_candidate, proposed_candidate
from pipeline_trace import build_trace
from scenarios import MODELS

TOP_N = 5


def _num(x):
    if isinstance(x, dict):
        return {str(k): _num(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_num(v) for v in x]
    if isinstance(x, np.generic):
        return x.item()
    if isinstance(x, np.ndarray):
        return x.tolist()
    return x


def run_analysis(persona: Persona, products: Dict[str, Product], correlations=None, n_paths: int = 2000,
                 step: float = 0.1, seed: int = 42, cma_mode: str = "advanced", scenario_model: str = "normal",
                 models: Sequence[str] = MODELS, backtest_windows=(1, 3, 5, 10)) -> Dict[str, Any]:
    proposal = proposed_candidate(persona)
    trace = build_trace(persona, products, n_paths=n_paths, step=step, seed=seed, correlations=correlations,
                        cma_mode=cma_mode, scenario_model=scenario_model, milp=True,
                        extra_candidates=[proposal] if proposal else None, keep_objects=True)
    obj = trace.pop("_objects")
    cands: Dict[str, Candidate] = obj["candidates"]
    prods, corr, order = obj["products"], obj["corr"], obj["order"]
    prov = obj["prov"] or snap.Provenance()
    ci_id = trace["recommendation"]["ci_id"]
    ci = cands[ci_id]
    if persona.options.get("advisory_fee_ci") if hasattr(persona, "options") else False:
        ci = ci_candidate(persona)
    chosen: List[str] = []
    for cid in trace["evaluator"]["ranking"]:
        if cid != ci_id and not cands[cid].is_ci and len(chosen) < TOP_N:
            chosen.append(cid)
    extra = [cid for cid, c in cands.items() if c.stage in ("M", "P") and cid not in chosen]
    pis = [cands[c] for c in chosen + extra]
    dec = decide(persona, prods, corr, ci, pis, models=models, n_paths=n_paths, seed=seed, prov=prov)
    id_of = {c.label: cid for cid, c in cands.items()}
    best_label = dec["best"]
    prop_label = proposal.label if proposal else None

    # risk block: normal-model paths for CI, best and proposal
    years = persona.horizon_age - persona.age
    shocks = make_shocks(len(order), years, n_paths, seed=seed, corr=corr)
    gamma = risk.gamma_for(persona, prov)
    risk_out = {}
    for name, label in (("ci", ci.label), ("best", best_label), ("proposed", prop_label)):
        if not label:
            continue
        c = ci if name == "ci" else next(x for x in pis if x.label == label)
        r, _ = evaluate(persona, prods, c, shocks, order, corr)
        w = np.array([(persona.current_weights() if c.is_ci else c.weights).get(p, 0.0) for p in order])
        er = np.array([prods[p].expense_ratio for p in order])
        mu = np.array([prods[p].expected_return for p in order])
        sig = np.array([prods[p].volatility for p in order])
        sim = risk.portfolio_sim_report(mu + sig * shocks, w, er)
        risk_out[name] = {"candidate": label, "candidate_id": id_of.get(label), **risk.goal_report(r, persona, gamma),
                          "portfolio": sim}

    # back-test the recommended PI and the client's proposal against the current holdings
    bt = {}
    for name, label in (("best", best_label), ("proposed", prop_label)):
        if not label:
            continue
        c = next(x for x in pis if x.label == label)
        bt[name] = run_backtest(persona, prods, c.weights, windows=backtest_windows, candidate=c)
        prov.merge(_prov_from(bt[name]))

    gate = json.loads((snap.SNAP / "yahoo_gate_report.json").read_text()) if (snap.SNAP / "yahoo_gate_report.json").exists() else {}
    models_tbl = {}
    for c in dec["candidates"]:
        models_tbl[c["candidate"]] = {m: {"nb": v["nb"], "ce_gain": v["ce_gain"], "ruin_ci": v["ruin_ci"],
                                          "ruin_pi": v["ruin_pi"], "vote": c["tests"]["model_votes"][m]}
                                      for m, v in c["by_model"].items()}
    provenance = {**prov.to_dict(),
                  "synthetic_products": trace.get("provenance", {}).get("synthetic_products", []),
                  "yahoo_gate": {"accepted": gate.get("accepted", []), "rejected": gate.get("rejected", [])},
                  "cma_mode": cma_mode, "scenario_models": list(models), "n_paths": n_paths, "seed": seed,
                  "data_window": trace.get("cma", {}).get("window")}
    trace["verdict"] = _num({
        "verdict": dec["verdict"], "best": best_label, "best_id": id_of.get(best_label),
        "proposed": prop_label, "proposed_id": id_of.get(prop_label) if prop_label else None,
        "rule": dec["rule"], "summary": dec["summary"], "breakeven_age": dec["breakeven_age"],
        "per_holding": dec["per_holding"], "flip_conditions": dec["flip_conditions"],
        "candidates": [{k: v for k, v in c.items() if k != "by_model"} | {"id": id_of.get(c["candidate"])}
                       for c in dec["candidates"]],
        "proposed_verdict": next((c["verdict"] for c in dec["candidates"] if c["candidate"] == prop_label), None),
    })
    trace["models"] = _num(models_tbl)
    trace["risk"] = _num(risk_out)
    trace["backtest"] = _num(bt)
    trace["provenance"] = _num(provenance)
    return _num(trace)


def _prov_from(bt: dict) -> snap.Provenance:
    p = snap.Provenance()
    for r in bt.get("provenance", {}).get("series", []):
        try:
            p.use(r["series_id"])
        except KeyError:
            pass
    for a in bt.get("provenance", {}).get("assumptions", []):
        if a["id"] in snap.assumptions():
            p.assumption(a["id"])
    return p
