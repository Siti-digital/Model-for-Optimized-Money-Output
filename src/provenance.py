"""Where every number comes from (ported and extended from the team's earlier engine's /api/data/sources).

sources_report() gathers, for the Sources screen and GET /api/data/sources:
- the data snapshot manifest (series id, source, tier, licence, as-of date) and the Yahoo quality gate;
- the pinned official tables (IRS, SSA, CMS ...) and their sources;
- the model assumptions with their rationale (data/assumptions.json);
- the capital market assumption firms (data/cma_providers/*.json) and J.P. Morgan's matrix (data/cma.json);
- the saved price histories (data/market/history/manifest.json);
- the decision register (docs/decision_register.json).
run_provenance(trace) lists what a single run consumed (forecast source, market model and its parameters).
"""
from __future__ import annotations

import glob
import json
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parent.parent


def _load(p: Path) -> Optional[Any]:
    try:
        return json.loads(p.read_text()) if p.exists() else None
    except Exception:  # noqa: BLE001
        return None


def sources_report() -> Dict[str, Any]:
    snap = ROOT / "data" / "snapshots"
    firms = []
    for f in sorted(glob.glob(str(ROOT / "data" / "cma_providers" / "*.json"))):
        d = _load(Path(f)) or {}
        src = d.get("source") or {}
        firms.append({"file": Path(f).name, "firm": d.get("provider") or src.get("firm") or Path(f).stem,
                      "name": d.get("document") or src.get("name"), "url": d.get("url") or src.get("url"),
                      "as_of": d.get("as_of") or src.get("as_of"), "horizon": d.get("horizon"),
                      "return_type": d.get("return_type"), "real_or_nominal": d.get("real_or_nominal"),
                      "classes": len(d.get("asset_classes") or {})})
    cma = _load(ROOT / "data" / "cma.json") or {}
    hist = _load(ROOT / "data" / "market" / "history" / "manifest.json")
    return {
        "manifest": _load(snap / "manifest.json"),
        "yahoo_gate": _load(snap / "yahoo_gate_report.json"),
        "official": {"sources": _load(ROOT / "data" / "official" / "sources.json"),
                     "values": _load(ROOT / "data" / "official" / "values.json")},
        "assumptions": _load(ROOT / "data" / "assumptions.json"),
        "cma": {"source": cma.get("source"), "inflation": {k: v for k, v in (cma.get("inflation") or {}).items()
                                                           if k != "correlations"},
                "n_asset_classes": len(cma.get("asset_classes") or {}), "firms": firms},
        "price_history": {"tickers": len(hist) if isinstance(hist, (list, dict)) else None,
                          "manifest": hist},
        "decision_register": _load(ROOT / "docs" / "decision_register.json"),
    }


def run_provenance(trace: Dict[str, Any]) -> Dict[str, Any]:
    """What this run consumed: forecast basis and firms, market model and parameters, official tables, histories."""
    inp = trace.get("inputs", {})
    mk = inp.get("market") or {}
    mm = trace.get("meta", {}).get("market_model") or {}
    bt = trace.get("backtest") or {}
    assumptions = _load(ROOT / "data" / "assumptions.json") or {}
    used_keys = {"t_copula": ["t_copula_dof"], "merton": ["merton_jump"], "heston": ["heston"],
                 "garch": ["garch_default"], "bootstrap": ["bootstrap_block_months"], "regime": ["regime_states"]}
    keys = list(used_keys.get(mm.get("returns", ""), [])) + ["milp", "transaction_cost", "bl_market_weights",
                                                             "ruin_target_for_sustainable_spending"]
    alist = assumptions.get("assumptions") or []
    amap = {a["id"]: a for a in alist} if isinstance(alist, list) else alist
    return {
        "forecasts": {"source": (mk.get("source") or {}).get("name"), "basis": mk.get("basis"),
                      "as_of": (mk.get("source") or {}).get("as_of")},
        "market_model": {"returns": mm.get("returns"), "parameters": mm.get("model_meta"),
                         "inflation": (mm.get("inflation") or {}).get("source")},
        "assumptions_used": [{"id": k, "value": amap[k]["value"], "rationale": amap[k].get("rationale")}
                             for k in keys if k in amap],
        "backtest_history": {"first_month": (bt.get("test_period") or {}).get("first_month"),
                             "last_month": (bt.get("test_period") or {}).get("last_month"),
                             "coverage": bt.get("coverage")},
    }
