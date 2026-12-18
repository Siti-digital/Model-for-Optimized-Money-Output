"""HTTP API exposing the pipeline trace to the web UI.

Run:  uvicorn api.server:app --reload --port 8765   (from repo root)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from cma import load_universe  # noqa: E402
from models import ACCOUNTS, TAX_CLASSES  # noqa: E402
from pipeline_trace import MIX_METHODS, build_trace, persona_from_dict, products_from_list  # noqa: E402
from frontier import load_policy  # noqa: E402
from risk import QUESTIONS, apply_risk_profile, public_tables  # noqa: E402
from states import STATES, public_table  # noqa: E402
from tax import STATUSES  # noqa: E402

app = FastAPI(title="MOMO (Model for Optimized Money Output) pipeline API")
app.add_middleware(GZipMiddleware, minimum_size=2000)  # traces are a few MB of JSON

from .gate import gate_middleware, router as _gate_router  # noqa: E402  (secret-code gate: /api/ answers 401 until unlocked)
app.middleware("http")(gate_middleware)
app.include_router(_gate_router)

from .agent_routes import router as _agent_router  # noqa: E402  (AI catalogue assistant; LangChain is imported lazily)
app.include_router(_agent_router)
from .firm_routes import router as _firm_router  # noqa: E402  (clients, run history, audit)
app.include_router(_firm_router)


class RunRequest(BaseModel):
    persona: Dict[str, Any]
    products: List[Dict[str, Any]]
    correlations: List[List[Any]] = Field(default_factory=list)
    n_paths: int = Field(2000, ge=100, le=5000)
    mix_method: str = "frontier"  # "frontier" (efficient frontier, default) or "grid" (comparison)
    n_mixes: int = Field(7, ge=1, le=12)  # frontier mixes (house models and the CI are added on top)
    step: float = Field(0.1, ge=0.01, le=0.5)  # grid method only; 1/step must be whole (0.1, 0.05, 0.02, 0.01)
    policy: Optional[Dict[str, Any]] = None  # house investment policy; None = data/policy.json, {"enabled": false} = off
    seed: int = 42
    scenario: str = "base"  # "base" (consensus assumptions) or "stochastic_cma" (assumptions drawn per path)
    evaluator: Optional[Dict[str, Any]] = None  # bootstrap, band, hurdle, crra (src/evaluator.py EvalConfig)
    step3: Optional[Dict[str, Any]] = None  # resample, transition_budgets, stability... (src/candidates.STEP3_DEFAULTS)


def _load_universe(cma_basis: str = "consensus"):
    """data/products.json + data/universe/*.json with market assumptions applied (src/cma.py)."""
    return load_universe(basis=cma_basis)


@app.get("/api/defaults")
def defaults(cma_basis: str = "consensus", persona: Optional[str] = None) -> Dict[str, Any]:
    """cma_basis: "consensus" (median across firms, default) or "jpm" (J.P. Morgan as published).
    persona: one of /api/personas (default: the reference couple, data/persona.json)."""
    import personas as pz
    if cma_basis not in ("consensus", "jpm"):
        raise HTTPException(status_code=422, detail="cma_basis must be 'consensus' or 'jpm'")
    products, overrides, market = _load_universe(cma_basis)
    try:
        pdict, extra = pz.load(persona, {p["id"] for p in products})
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    if extra:  # the persona's own products: new ones, and catalogue ones re-priced with the client's contract costs
        own = {p["id"] for p in extra}
        products = [p for p in products if p["id"] not in own] + extra
    return {"persona": pdict, "persona_id": persona or pz.DEFAULT_ID, "personas": pz.list_personas(),
            "products": products, "correlations": overrides, "market": market,
            "risk": public_tables(), "policy": load_policy(), "states": public_table()}


@app.get("/api/personas")
def personas_list() -> List[Dict[str, Any]]:
    import personas as pz
    return pz.list_personas()


@app.get("/api/data/sources")
def data_sources() -> Dict[str, Any]:
    """Where every number comes from: the data snapshot manifest (series, source, licence, as-of date), the model
    assumptions with their rationale, the forecast firms, and the official tables the engine uses."""
    from provenance import sources_report
    return sources_report()


def _validate(persona, products) -> None:
    if not 1 <= len(products) <= 300:
        raise ValueError("Use between 1 and 300 products.")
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
    if persona.risk_answers is not None and (len(persona.risk_answers) != len(QUESTIONS)
                                             or any(not 1 <= int(a) <= 5 for a in persona.risk_answers)):
        raise ValueError(f"risk_answers needs {len(QUESTIONS)} answers, each 1-5.")
    if not 0 < persona.min_success_probability < 1:
        raise ValueError("Success target must be between 0% and 100%.")
    from withdrawals import SPENDING_RULES, STRATEGIES as WD
    if persona.spending_rule not in SPENDING_RULES:
        raise ValueError(f"Spending rule must be one of {SPENDING_RULES}.")
    if persona.withdrawal_strategy not in WD:
        raise ValueError(f"Withdrawal strategy must be one of {list(WD)}.")
    for o in persona.withdrawal_options or []:
        if o not in WD:
            raise ValueError(f"Unknown withdrawal strategy {o!r}.")


def _validate_policy(p: Dict[str, Any]) -> None:
    if p.get("enabled") is False:
        return
    def frac(x, name):
        if not isinstance(x, (int, float)) or not 0 <= x <= 1:
            raise ValueError(f"Policy: {name} must be between 0 and 1.")
    core = p.get("core") or {}
    if not isinstance(core.get("ids", []), list):
        raise ValueError("Policy: core.ids must be a list of product ids.")
    frac(core.get("max_weight", 1), "core max weight")
    frac(core.get("min_total", 0), "core minimum total")
    frac(p.get("satellite_max_weight", 1), "satellite max weight")
    frac(p.get("min_position", 0), "minimum position")
    for k, v in (p.get("category_caps") or {}).items():
        frac(v, f"cap for {k}")
    band = p.get("international_share_of_equity") or {}
    frac(band.get("min", 0), "international minimum")
    frac(band.get("max", 1), "international maximum")
    if band and band.get("min", 0) > band.get("max", 1):
        raise ValueError("Policy: international minimum is above the maximum.")


@app.post("/api/run")
def run(req: RunRequest) -> Dict[str, Any]:
    try:
        products = products_from_list(req.products)
        persona = persona_from_dict(req.persona)
        _validate(persona, products)
        if req.mix_method not in MIX_METHODS:
            raise ValueError(f"mix_method must be one of {MIX_METHODS}")
        _, _, market = _load_universe()
        if req.policy is not None:
            _validate_policy(req.policy)
        return build_trace(persona, products, n_paths=req.n_paths, step=req.step, seed=req.seed,
                           correlations=req.correlations, mix_method=req.mix_method, n_mixes=req.n_mixes,
                           market=market, policy=req.policy, scenario=req.scenario,
                           evaluator=req.evaluator, step3=req.step3)
    except KeyError as e:
        raise HTTPException(status_code=422, detail=f"Missing or unknown field: {e}")
    except (TypeError, ValueError, ZeroDivisionError) as e:
        raise HTTPException(status_code=422, detail=str(e))


# ---------------------------------------------------------------- start-then-poll runs (and the remote engine)
#
# A full analysis takes about a minute on an 8-core machine and much longer on a small one, longer than proxies
# allow for one request (Cloudflare: 100 s). POST /api/run/start returns a job id at once; GET /api/run/{id} returns
# the status, then the trace. With ENGINE_URL set (the deployed site), both calls are forwarded to that engine (the
# GPU machine, behind scripts/ollama_gateway.py) with "Authorization: Bearer ENGINE_API_KEY".

import os as _os
import threading as _threading
import time as _time
import uuid as _uuid
from concurrent.futures import ThreadPoolExecutor as _Pool

ENGINE_URL = _os.environ.get("ENGINE_URL", "").rstrip("/")
ENGINE_API_KEY = _os.environ.get("ENGINE_API_KEY", "")
_JOBS: Dict[str, Dict[str, Any]] = {}
_JOBS_LOCK = _threading.Lock()
_POOL = _Pool(max_workers=1)  # one analysis at a time: each one already uses every core
MAX_JOBS = 8


def _remote(method: str, path: str, body: Optional[bytes] = None):
    import httpx
    from fastapi import Response
    h = {"Authorization": f"Bearer {ENGINE_API_KEY}", "Accept-Encoding": "gzip"}
    if body is not None:
        h["Content-Type"] = "application/json"
    try:
        r = httpx.request(method, ENGINE_URL + path, content=body, headers=h, timeout=httpx.Timeout(90.0, connect=15.0))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"The analysis engine is not reachable ({type(e).__name__}). "
                                                    f"Is the engine machine on?")
    return Response(content=r.content, status_code=r.status_code, media_type="application/json")


from firm import store as _store  # noqa: E402  (clients, runs, AI results: Postgres or a local SQLite file)
_PROCESS_START = _store.now()
import logging as _logging  # noqa: E402
_log = _logging.getLogger("momo.jobs")


def _db(fn, *a, **kw):
    """Database writes from the job threads never break a run: they are logged and the run goes on."""
    try:
        return fn(*a, **kw)
    except Exception as e:  # noqa: BLE001
        _log.warning("database: %s failed: %s", getattr(fn, "__name__", fn), e)
        return None


def submit_run(payload: Dict[str, Any], client_id: Optional[str] = None, source: str = "ui", label: str = "") -> str:
    """Queue an analysis and return its id. On the deployed site (ENGINE_URL) the engine machine runs it; either way
    the run is recorded in the database with the client it belongs to, so it can be found again after a reload."""
    body = {**payload, "client_id": client_id, "source": source, "label": label}
    if ENGINE_URL:
        import httpx
        r = httpx.post(ENGINE_URL + "/api/run/start", content=json.dumps(body).encode(), timeout=60,
                       headers={"Authorization": f"Bearer {ENGINE_API_KEY}", "Content-Type": "application/json"})
        if r.status_code >= 400:
            raise HTTPException(status_code=r.status_code, detail=r.json().get("detail", r.text) if r.content else "")
        return r.json()["job"]
    req = RunRequest.model_validate(payload)
    job = _uuid.uuid4().hex
    with _JOBS_LOCK:
        if len(_JOBS) >= MAX_JOBS:  # forget the oldest finished jobs (they are in the database)
            for k in sorted(_JOBS, key=lambda k: _JOBS[k]["t0"])[: len(_JOBS) - MAX_JOBS + 1]:
                if _JOBS[k]["status"] != "running":
                    _JOBS.pop(k, None)
        _JOBS[job] = {"status": "queued", "t0": _time.time(), "client_id": client_id}
    _db(_store.create_run, job, payload, client_id, source, label)

    def work():
        from api.run_worker import RunFailed, run_isolated
        _JOBS[job].update(status="running", started=_time.time())
        _db(_store.run_started, job)

        def progress(p):
            _JOBS[job].update(progress=p)
            _db(_store.run_progress, job, p)
        try:
            if _os.environ.get("MOMO_RUN_INPROCESS") == "1":  # tests: no child process
                import pipeline_trace as _pt
                _pt.PROGRESS = progress
                try:
                    tr_ = run(req)
                finally:
                    _pt.PROGRESS = None
            else:
                try:
                    tr_ = run_isolated(payload, progress)
                except RunFailed as e:
                    raise HTTPException(status_code=e.code, detail=str(e))
            tr_.setdefault("meta", {})["run_id"] = job  # the AI layer refers to the stored run by this id
            if client_id:
                tr_["meta"]["client_id"] = client_id
            secs = round(_time.time() - _JOBS[job]["t0"], 1)
            _db(_store.run_done, job, tr_, secs)
            _JOBS[job].update(status="done", trace=tr_, seconds=secs)
        except HTTPException as e:
            _JOBS[job].update(status="error", error=str(e.detail), code=e.status_code)
            _db(_store.run_failed, job, str(e.detail))
        except Exception as e:  # noqa: BLE001
            _JOBS[job].update(status="error", error=f"{type(e).__name__}: {e}", code=500)
            _db(_store.run_failed, job, f"{type(e).__name__}: {e}")
    _POOL.submit(work)
    return job


@app.post("/api/run/start")
async def run_start(request: Request):
    body = await request.body()
    try:
        raw = json.loads(body or b"{}")
    except ValueError:
        raise HTTPException(status_code=422, detail="Body must be JSON.")
    meta = {k: raw.pop(k, None) for k in ("client_id", "source", "label")}
    if ENGINE_URL:
        return _remote("POST", "/api/run/start", body)
    try:
        RunRequest.model_validate(raw)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=422, detail=str(e))
    job = submit_run(raw, meta["client_id"], meta["source"] or "ui", meta["label"] or "")
    return {"job": job, "status": "queued"}


def run_state(job: str) -> Dict[str, Any]:
    """The state of an analysis as a dict (no trace): status, progress, error. Memory first, then the database."""
    j = _JOBS.get(job)
    if j is not None and not ENGINE_URL:
        if j["status"] in ("queued", "running"):
            ahead = sum(1 for k, x in _JOBS.items() if x["status"] in ("queued", "running") and x["t0"] < j["t0"])
            return {"status": j["status"], "elapsed": round(_time.time() - j["t0"], 1), "progress": j.get("progress"),
                    "queued_ahead": ahead}
        return {"status": j["status"], "seconds": j.get("seconds"), "error": j.get("error")}
    r = _db(_store.get_run, job)
    if r is None:
        return {"status": "unknown"}
    return {"status": r["status"], "progress": r.get("progress"), "error": r.get("error"),
            "seconds": r.get("seconds"), "summary": r.get("summary"), "client_id": r.get("client_id")}


def run_trace(job: str) -> Optional[Dict[str, Any]]:
    j = _JOBS.get(job)
    if j is not None and j.get("status") == "done":
        return j["trace"]
    r = _db(_store.get_run, job, with_trace=True)
    return (r or {}).get("trace")


@app.get("/api/run/{job}")
def run_status(job: str):
    # A finished run is read from the database wherever it ran (no trip to the engine machine).
    rec = _db(_store.get_run, job)
    if rec is not None and rec["status"] == "done":
        tr_ = run_trace(job)
        if tr_ is not None:
            return {"status": "done", "seconds": rec.get("seconds"), "trace": tr_}
    if rec is not None and rec["status"] in ("error", "interrupted"):
        raise HTTPException(status_code=409 if rec["status"] == "interrupted" else 500, detail=rec.get("error") or
                            "The analysis failed.")
    if ENGINE_URL:
        return _remote("GET", f"/api/run/{job}")
    j = _JOBS.get(job)
    if j is None:
        if rec is not None:  # queued/running in the database but not in this process: another engine or lost
            return {"status": rec["status"], "progress": rec.get("progress"), "elapsed": None, "queued_ahead": 0}
        raise HTTPException(status_code=404, detail="Unknown run (the engine may have restarted). Run again.")
    if j["status"] == "done":
        return {"status": "done", "seconds": j.get("seconds"), "trace": j["trace"]}
    if j["status"] == "error":
        raise HTTPException(status_code=j.get("code", 500), detail=j["error"])
    queued_ahead = sum(1 for k, x in _JOBS.items() if x["status"] in ("queued", "running") and x["t0"] < j["t0"])
    try:
        load = _os.getloadavg()[0]
        cores = _os.cpu_count() or 1
    except OSError:
        load, cores = None, None
    return {"status": j["status"], "elapsed": round(_time.time() - j["t0"], 1), "progress": j.get("progress"),
            "queued_ahead": queued_ahead, "machine": {"load": load, "cores": cores,
                                                    "busy": bool(load is not None and load > 0.5 * cores)}}


@app.on_event("startup")
def _firm_startup() -> None:
    """The engine machine (no ENGINE_URL) owns the runs: anything it was running before a restart is marked
    interrupted, and an empty book is seeded with the sample clients."""
    if ENGINE_URL:
        return
    n = _db(_store.mark_interrupted, _PROCESS_START)
    if n:
        _log.warning("marked %s runs interrupted by the restart", n)

    def seed():
        import personas as pz
        ids = {p["id"] for p in _load_universe()[0]}
        for meta in pz.list_personas():
            yield pz.load(meta["id"], ids)
    _db(_store.seed_clients, seed())

    def backfill():
        try:
            n = _db(_store.backfill_summaries)
            if n:
                _log.info("added the yearly return to %s saved analyses", n)
        except Exception as e:  # noqa: BLE001 - a summary refresh must never stop the server
            _log.warning("summary backfill failed: %s", e)
    import threading as _th
    _th.Thread(target=backfill, daemon=True, name="summary-backfill").start()


# ---------------------------------------------------------------- the AI layer (src/ai/), start-then-poll
#
# POST /api/ai/start {"task", "run": <analysis job id>, "args": {...}} -> {"job"}; GET /api/ai/{job}.
# Tasks: narrate, review, ask {question, history}, scenario {text}, compliance
# (need the stored run), intake {text | pdf_base64}, consistency {persona, products}. One AI job at a time (one GPU).
# With ENGINE_URL set, both calls are forwarded to the engine machine, where the runs and the model are.

_AI_JOBS: Dict[str, Dict[str, Any]] = {}
_AI_POOL = _Pool(max_workers=1)


def _pdf_text(b64: str) -> str:
    import base64
    import io
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(base64.b64decode(b64)))
    return "\n".join((p.extract_text() or "") for p in r.pages[:20])


@app.post("/api/ai/start")
async def ai_start(request: Request):
    body = await request.body()
    if ENGINE_URL:
        return _remote("POST", "/api/ai/start", body)
    import json as _json
    try:
        req = _json.loads(body or b"{}")
    except ValueError:
        raise HTTPException(status_code=422, detail="Body must be JSON.")
    from ai import features as F
    task = req.get("task")
    args = req.get("args") or {}
    if task not in F.TASKS and task not in ("intake", "consistency"):
        raise HTTPException(status_code=422, detail=f"Unknown AI task {task!r}.")
    tr = None
    if task in F.NEEDS_RUN:
        tr = run_trace(str(req.get("run") or ""))
        if tr is None:
            raise HTTPException(status_code=404, detail="That analysis was not found. Run the analysis again.")
    job = _uuid.uuid4().hex
    _AI_JOBS[job] = {"status": "queued", "t0": _time.time(), "task": task}
    while len(_AI_JOBS) > 40:
        _AI_JOBS.pop(next(iter(_AI_JOBS)))

    def work():
        _AI_JOBS[job]["status"] = "running"
        try:
            if task == "ask":
                out = F.ask(tr, str(args.get("question", "")), args.get("history"))
            elif task == "scenario":
                out = F.scenario(tr, str(args.get("text", "")))
            elif task == "intake":
                text = _pdf_text(args["pdf_base64"]) if args.get("pdf_base64") else str(args.get("text", ""))
                out = F.intake(text, _load_universe()[0])
            elif task == "consistency":
                prods = {p["id"]: p for p in (args.get("products") or _load_universe()[0])}
                out = F.consistency(args.get("persona") or {}, prods)
            else:
                out = F.TASKS[task](tr)
            _AI_JOBS[job].update(status="done", result=out, seconds=round(_time.time() - _AI_JOBS[job]["t0"], 1))
            if req.get("run") and task in F.NEEDS_RUN:  # kept with the run, so the AI tab survives a reload
                _db(_store.save_ai, str(req["run"]), task, {k: v for k, v in args.items() if k != "history"},
                    "done", out, ai_id=job[:16])
        except Exception as e:  # noqa: BLE001
            _AI_JOBS[job].update(status="error", error=f"{type(e).__name__}: {e}")
    _AI_POOL.submit(work)
    ahead = sum(1 for k, x in _AI_JOBS.items() if x["status"] in ("queued", "running") and k != job)
    return {"job": job, "status": "queued", "queued_ahead": ahead}


@app.get("/api/ai/health")
def ai_health():
    if ENGINE_URL:
        return _remote("GET", "/api/ai/health")
    from ai import llm
    return llm.status()


@app.get("/api/ai/{job}")
def ai_status(job: str):
    if ENGINE_URL:
        return _remote("GET", f"/api/ai/{job}")
    j = _AI_JOBS.get(job)
    if j is None:
        raise HTTPException(status_code=404, detail="Unknown AI job (the engine may have restarted).")
    if j["status"] == "done":
        return {"status": "done", "seconds": j.get("seconds"), "result": j["result"]}
    if j["status"] == "error":
        raise HTTPException(status_code=500, detail=j["error"])
    ahead = sum(1 for k, x in _AI_JOBS.items() if x["status"] in ("queued", "running") and x["t0"] < j["t0"])
    return {"status": j["status"], "elapsed": round(_time.time() - j["t0"], 1), "task": j["task"], "queued_ahead": ahead}


class ProfileRequest(BaseModel):
    persona: Dict[str, Any]


@app.post("/api/risk-profile")
def risk_profile(req: ProfileRequest) -> Dict[str, Any]:
    """The risk profile and the limits it sets, for live display while the questionnaire is filled in."""
    try:
        persona = persona_from_dict(req.persona)
        prof = apply_risk_profile(persona)
    except KeyError as e:
        raise HTTPException(status_code=422, detail=f"Missing or unknown field: {e}")
    except (TypeError, ValueError, ZeroDivisionError) as e:
        raise HTTPException(status_code=422, detail=str(e))
    return {"profile": prof.to_dict(),
            "limits": {"max_volatility": persona.max_volatility, "min_volatility": persona.min_volatility,
                       "equity_min": persona.equity_min, "equity_max": persona.equity_max,
                       "max_commodity_weight": persona.max_commodity_weight,
                       "max_gold_weight": persona.max_gold_weight,
                       "max_single_commodity_weight": persona.max_single_commodity_weight,
                       "min_success_probability": persona.min_success_probability}}


@app.get("/api/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}


# Serve the built frontend (web/dist) when present, e.g. in production.
_DIST = ROOT / "web" / "dist"
if _DIST.is_dir():
    from fastapi.staticfiles import StaticFiles

    app.mount("/", StaticFiles(directory=_DIST, html=True), name="web")
