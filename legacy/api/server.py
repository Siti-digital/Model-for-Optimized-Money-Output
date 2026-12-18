"""HTTP API exposing the pipeline trace to the web UI.

Run:  uvicorn api.server:app --reload --port 8765   (from repo root)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from models import ACCOUNTS, TAX_CLASSES  # noqa: E402
from pipeline_trace import build_trace, persona_from_dict, products_from_list  # noqa: E402
from states import STATES, public_table  # noqa: E402
from tax import STATUSES  # noqa: E402

app = FastAPI(title="momo pipeline API")
app.add_middleware(GZipMiddleware, minimum_size=2000)  # traces are a few MB of JSON


class RunRequest(BaseModel):
    persona: Optional[Dict[str, Any]] = None  # required unless persona_id is given
    products: Optional[List[Dict[str, Any]]] = None
    persona_id: Optional[str] = None  # load a saved persona (data/personas) with its own product universe
    correlations: List[List[Any]] = Field(default_factory=list)
    n_paths: int = Field(2000, ge=100, le=10000)
    step: float = Field(0.1, gt=0, le=0.5)
    seed: int = 42
    cma_mode: Literal["legacy", "simple", "advanced"] = "legacy"
    scenario_model: Literal["normal", "bootstrap", "garch", "heston", "regime", "merton", "t_copula"] = "normal"
    # opt-in: cross-model verdict, back-test, risk and provenance (adds verdict/models/backtest/risk/provenance)
    analysis: bool = False


class BacktestRequest(BaseModel):
    persona: Optional[Dict[str, Any]] = None
    products: Optional[List[Dict[str, Any]]] = None
    persona_id: Optional[str] = None
    pi_weights: Optional[Dict[str, float]] = None  # default: the persona's proposed PI
    windows: List[int] = Field(default_factory=lambda: [1, 3, 5, 10])


def _resolve(req) -> tuple:
    """(persona, products, correlations) from persona_id or from the posted persona/products."""
    req_corr = getattr(req, "correlations", None) or []
    if req.persona_id:
        from personas import load
        persona, products, corr, _ = load(req.persona_id)
        if req.persona:  # posted fields override the saved persona (e.g. edited in the UI)
            persona = persona_from_dict(req.persona)
        if req.products:
            products = products_from_list(req.products)
        return persona, products, req_corr or corr
    if req.persona is None or req.products is None:
        raise ValueError("Send persona and products, or a persona_id.")
    return persona_from_dict(req.persona), products_from_list(req.products), req_corr


def _load_products_file() -> Dict[str, Any]:
    return json.loads((ROOT / "data/products.json").read_text())


@app.get("/api/defaults")
def defaults() -> Dict[str, Any]:
    persona = json.loads((ROOT / "data/persona.json").read_text())
    persona.pop("_note", None)
    pf = _load_products_file()
    from personas import list_personas
    return {"persona": persona, "products": pf["products"], "correlations": pf.get("correlation_overrides", []),
            "states": public_table(), "personas": list_personas()}


def _validate(persona, products) -> None:
    if not 1 <= len(products) <= 8:
        raise ValueError("Use between 1 and 8 products.")
    if not any(p.open_to_new_money for p in products.values()):
        raise ValueError("At least one product must be open to new money.")
    for p in products.values():
        if p.tax_class not in TAX_CLASSES:
            raise ValueError(f"{p.id}: unknown tax class {p.tax_class!r}")
        if p.volatility < 0 or not -1 <= p.corr_equity <= 1:
            raise ValueError(f"{p.id}: volatility must be >= 0 and correlation between -1 and 1")
    unknown = {h.product_id for h in persona.current_portfolio} - set(products)
    if unknown:
        raise ValueError(f"Holdings reference unknown products: {sorted(unknown)}")
    bad = {h.account for h in persona.current_portfolio} - set(ACCOUNTS)
    if bad:
        raise ValueError(f"Unknown account types: {sorted(bad)}")
    if persona.total_value <= 0:
        raise ValueError("The current portfolio must hold something.")
    if persona.horizon_age <= persona.age:
        raise ValueError("Horizon age must be after current age.")
    if persona.horizon_age - persona.age > 70:
        raise ValueError("Horizon is limited to 70 years.")
    if persona.state not in STATES:
        raise ValueError(f"Unknown state {persona.state!r}")
    if persona.filing_status not in STATUSES:
        raise ValueError(f"Filing status must be one of {STATUSES}")
    if not 62 <= persona.ss_claim_age <= 70:
        raise ValueError("Social Security claim age must be 62-70.")


@app.post("/api/run")
def run(req: RunRequest) -> Dict[str, Any]:
    try:
        persona, products, corr = _resolve(req)
        _validate(persona, products)
        if req.analysis:
            from analysis import run_analysis
            core = [p for p in products.values() if p.open_to_new_money and not p.is_commodity]
            step = max(req.step, 0.25) if len(core) > 4 else req.step  # memory: keep the grid small
            cma = req.cma_mode if req.cma_mode != "legacy" else "advanced"
            return run_analysis(persona, products, corr, n_paths=req.n_paths, step=step, seed=req.seed,
                                cma_mode=cma, scenario_model=req.scenario_model)
        return build_trace(persona, products, n_paths=req.n_paths, step=req.step, seed=req.seed,
                           correlations=corr, cma_mode=req.cma_mode,
                           scenario_model=req.scenario_model)
    except KeyError as e:
        raise HTTPException(status_code=422, detail=f"Missing or unknown field: {e}")
    except (TypeError, ValueError, ZeroDivisionError) as e:
        raise HTTPException(status_code=422, detail=str(e))


@app.post("/api/backtest")
def backtest(req: BacktestRequest) -> Dict[str, Any]:
    try:
        from backtest import run_backtest
        from personas import proposed_candidate
        persona, products, _ = _resolve(req)
        _validate(persona, products)
        cand = None
        weights = req.pi_weights
        if weights is None:
            cand = proposed_candidate(persona)
            if cand is None:
                raise ValueError("No pi_weights given and the persona has no proposed PI.")
            weights = cand.weights
        from analysis import _num
        return _num(run_backtest(persona, products, weights, windows=tuple(req.windows), candidate=cand))
    except KeyError as e:
        raise HTTPException(status_code=422, detail=f"Missing or unknown field: {e}")
    except (TypeError, ValueError, ZeroDivisionError) as e:
        raise HTTPException(status_code=422, detail=str(e))


@app.get("/api/data/sources")
def data_sources() -> Dict[str, Any]:
    """Provenance of every number: snapshot manifest, Yahoo gate report, pinned official files, assumptions."""
    def _load(p: Path):
        return json.loads(p.read_text()) if p.exists() else None
    snap = ROOT / "data" / "snapshots"
    return {"manifest": _load(snap / "manifest.json"), "yahoo_gate": _load(snap / "yahoo_gate_report.json"),
            "official": {"sources": _load(ROOT / "data/official/sources.json"),
                         "values": _load(ROOT / "data/official/values.json")},
            "assumptions": _load(ROOT / "data/assumptions.json")}


@app.get("/api/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


# Serve the built frontend (web/dist) when present, e.g. in production.
_DIST = ROOT / "web" / "dist"
if _DIST.is_dir():
    from fastapi.staticfiles import StaticFiles

    app.mount("/", StaticFiles(directory=_DIST, html=True), name="web")
