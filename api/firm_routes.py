"""Client book, run history and audit log (src/firm/store.py). Included from api/server.py.

Both the web server and the engine machine read and write the same database, so these routes are served
wherever the request lands; only running an analysis goes to the engine machine.
"""
from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Header, HTTPException, Response
from pydantic import BaseModel, Field

from firm import store

router = APIRouter(prefix="/api", tags=["firm"])


def _actor(x_actor: Optional[str]) -> str:
    return x_actor if x_actor in ("advisor", "assistant") else "advisor"


_RANGES = {"age": (18, 110), "retirement_age": (30, 90), "horizon_age": (50, 120), "annual_spending_real": (0, 5e7),
           "annual_income": (0, 5e7), "social_security_fra_benefit": (0, 2e5), "ss_claim_age": (62, 70),
           "annual_401k_contribution": (0, 1e6), "min_success_probability": (0, 1), "max_volatility": (0, 1),
           "advisory_fee": (0, 0.05), "healthcare_share": (0, 1), "survivor_spending_share": (0, 1),
           "inflation": (-0.05, 0.25)}


def profile_errors(p: Dict[str, Any]) -> List[str]:
    """Values a client profile must have (in addition to what the engine itself requires)."""
    errs = []
    for k, (lo, hi) in _RANGES.items():
        v = p.get(k)
        if v is None:
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            errs.append(f"{k} must be a number (got {v!r})")
        elif not lo <= v <= hi:
            errs.append(f"{k} must be between {lo:g} and {hi:g} (got {v:g})")
    if not errs and isinstance(p.get("age"), (int, float)) and isinstance(p.get("horizon_age"), (int, float)) \
            and p["horizon_age"] <= p["age"]:
        errs.append("the plan-to age must be above the client's age")
    if p.get("filing_status") not in (None, "single", "married_joint"):
        errs.append("filing_status must be single or married_joint")
    st = p.get("state")
    if st is not None and not (isinstance(st, str) and len(st) == 2 and st.isalpha()):
        errs.append("state must be a two-letter code")
    for h in p.get("current_portfolio") or []:
        if not isinstance(h.get("value"), (int, float)) or h["value"] < 0:
            errs.append(f"holding {h.get('product_id')} needs a value of 0 or more")
    return errs


def _check_persona(p: Dict[str, Any]) -> None:
    from pipeline_trace import persona_from_dict
    errs = profile_errors(p)
    if errs:
        raise HTTPException(status_code=422, detail="The client profile is not valid: " + "; ".join(errs[:6]))
    try:
        persona_from_dict(copy.deepcopy(p))
    except (KeyError, TypeError, ValueError) as e:
        raise HTTPException(status_code=422, detail=f"The client profile is not valid: {e}")


def template_persona(template: Optional[str] = None):
    """A starting profile: one of the sample personas (data/personas), with its own extra products."""
    import personas as pz
    from . import server
    ids = {p["id"] for p in server._load_universe()[0]}
    try:
        return pz.load(template, ids)
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


class ClientIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    persona: Optional[Dict[str, Any]] = None
    template: Optional[str] = Field(None, max_length=80)
    policy: Optional[Dict[str, Any]] = None
    products: Optional[List[Dict[str, Any]]] = None
    notes: str = Field("", max_length=20000)
    tags: List[str] = Field(default_factory=list)
    advisor: str = Field("", max_length=120)


class ClientPatch(BaseModel):
    name: Optional[str] = Field(None, max_length=200)
    persona: Optional[Dict[str, Any]] = None
    persona_patch: Optional[Dict[str, Any]] = None
    policy: Optional[Dict[str, Any]] = None
    products: Optional[List[Dict[str, Any]]] = None
    notes: Optional[str] = Field(None, max_length=20000)
    tags: Optional[List[str]] = None
    advisor: Optional[str] = Field(None, max_length=120)
    status: Optional[str] = None
    settings: Optional[Dict[str, Any]] = None


class RunPatch(BaseModel):
    label: Optional[str] = Field(None, max_length=200)
    note: Optional[str] = Field(None, max_length=20000)
    starred: Optional[bool] = None


def create_client(body: ClientIn, actor: str) -> Dict[str, Any]:
    if body.persona:
        persona, extra = body.persona, body.products or []
    else:
        persona, extra = template_persona(body.template)
        persona = {k: v for k, v in persona.items() if not k.startswith("_")}
    persona = {**persona, "name": body.name.strip()}
    _check_persona(persona)
    return store.create_client(body.name, persona, policy=body.policy, notes=body.notes, tags=body.tags,
                               advisor=body.advisor, actor=actor, products=extra)


def client_inputs(client_id: str) -> Dict[str, Any]:
    """Everything the analysis needs for this client, in the shape of /api/defaults: the catalogue plus the client's
    own products, the client's profile, and its policy (the house policy unless overridden)."""
    from frontier import load_policy
    from . import server
    c = store.get_client(client_id)
    if c is None:
        raise HTTPException(status_code=404, detail="No such client.")
    products, overrides, market = server._load_universe()
    have = {p["id"] for p in products}
    own = {p.get("id"): p for p in (c.get("products") or [])}
    # the client's own products: funds only they hold, and their changes to catalogue products (by id)
    products = [own.get(p["id"], p) for p in products] + [p for pid, p in own.items() if pid not in have]
    return {"client": {k: v for k, v in c.items() if k not in ("persona", "products")},
            "persona": c["persona"], "products": products, "correlations": overrides, "market": market,
            "policy": c.get("policy") or load_policy(), "policy_override": c.get("policy") is not None}


# ---------------------------------------------------------------- clients

@router.get("/firm/status")
def firm_status() -> Dict[str, Any]:
    try:
        return {"ok": True, "backend": store.backend(), "clients": len(store.list_clients(limit=1000, status="all"))}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}


@router.get("/clients")
def clients_list(q: str = "", status: str = "active", limit: int = 200, offset: int = 0) -> List[Dict[str, Any]]:
    return store.list_clients(q, status, limit, offset)


@router.post("/clients")
def clients_create(body: ClientIn, x_actor: Optional[str] = Header(None)) -> Dict[str, Any]:
    try:
        return create_client(body, _actor(x_actor))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get("/clients/{client_id}")
def clients_get(client_id: str) -> Dict[str, Any]:
    c = store.get_client(client_id)
    if c is None:
        raise HTTPException(status_code=404, detail="No such client.")
    return c


@router.get("/clients/{client_id}/inputs")
def clients_inputs(client_id: str) -> Dict[str, Any]:
    return client_inputs(client_id)


@router.patch("/clients/{client_id}")
def clients_patch(client_id: str, body: ClientPatch, x_actor: Optional[str] = Header(None)) -> Dict[str, Any]:
    patch = body.model_dump(exclude_unset=True)
    if "persona" in patch and patch["persona"] is not None:
        _check_persona(patch["persona"])
    try:
        return store.update_client(client_id, patch, _actor(x_actor))
    except KeyError:
        raise HTTPException(status_code=404, detail="No such client.")
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.delete("/clients/{client_id}")
def clients_delete(client_id: str, x_actor: Optional[str] = Header(None)) -> Dict[str, Any]:
    if not store.delete_client(client_id, _actor(x_actor)):
        raise HTTPException(status_code=404, detail="No such client.")
    return {"deleted": client_id}


@router.get("/clients/{client_id}/runs")
def clients_runs(response: Response, client_id: str, limit: int = 50, offset: int = 0) -> List[Dict[str, Any]]:
    response.headers["X-Total-Count"] = str(store.count_runs(client_id))
    return store.list_runs(client_id, limit, offset=offset)


# ---------------------------------------------------------------- runs

@router.get("/runs")
def runs_list(response: Response, client_id: Optional[str] = None, status: Optional[str] = None, limit: int = 50,
              offset: int = 0) -> List[Dict[str, Any]]:
    response.headers["X-Total-Count"] = str(store.count_runs(client_id, status))
    return store.list_runs(client_id, limit, status, offset)


@router.get("/runs/{run_id}")
def runs_get(run_id: str) -> Dict[str, Any]:
    r = store.get_run(run_id)
    if r is None:
        raise HTTPException(status_code=404, detail="No such run.")
    return r


@router.get("/runs/{run_id}/request")
def runs_request(run_id: str) -> Dict[str, Any]:
    """What was sent to the engine: re-open a run's exact inputs."""
    r = store.get_run(run_id, with_request=True)
    if r is None:
        raise HTTPException(status_code=404, detail="No such run.")
    return r["request"] or {}


@router.patch("/runs/{run_id}")
def runs_patch(run_id: str, body: RunPatch, x_actor: Optional[str] = Header(None)) -> Dict[str, Any]:
    r = store.patch_run(run_id, body.model_dump(exclude_unset=True), _actor(x_actor))
    if r is None:
        raise HTTPException(status_code=404, detail="No such run.")
    return r


@router.delete("/runs/{run_id}")
def runs_delete(run_id: str, x_actor: Optional[str] = Header(None)) -> Dict[str, Any]:
    if not store.delete_run(run_id, _actor(x_actor)):
        raise HTTPException(status_code=404, detail="No such run.")
    return {"deleted": run_id}


@router.get("/runs/{run_id}/ai")
def runs_ai(run_id: str) -> List[Dict[str, Any]]:
    return store.list_ai(run_id)


@router.get("/audit")
def audit(response: Response, client_id: Optional[str] = None, limit: int = 100, offset: int = 0,
          kind: Optional[str] = None) -> List[Dict[str, Any]]:
    """Newest first, a page at a time (limit, offset); the total for the same filter is in X-Total-Count."""
    response.headers["X-Total-Count"] = str(store.count_audit(client_id, kind))
    return store.list_audit(client_id, limit, offset, kind)


# ---------------------------------------------------------------- a client's work: AI results, documents, activity

@router.get("/clients/{client_id}/ai")
def clients_ai(client_id: str, task: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    """Explanations, reviews, answers, compliance checks and what-ifs on any of the client's analyses."""
    return store.client_ai(client_id, task.split(",") if task else None, min(limit, 300))


@router.delete("/clients/{client_id}/ai/{ai_id}")
def clients_ai_delete(client_id: str, ai_id: str) -> Dict[str, Any]:
    if not any(r["id"] == ai_id for r in store.client_ai(client_id, None, 1000)):
        raise HTTPException(status_code=404, detail="No such result for this client.")
    store.delete_ai(ai_id, client_id)
    return {"deleted": ai_id}


@router.get("/clients/{client_id}/documents")
def clients_documents(client_id: str) -> List[Dict[str, Any]]:
    return store.list_documents(client_id)


@router.delete("/clients/{client_id}/documents/{aid}")
def clients_documents_delete(client_id: str, aid: str) -> Dict[str, Any]:
    if not store.unlink_document(client_id, aid):
        raise HTTPException(status_code=404, detail="No such document for this client.")
    return {"removed": aid}


@router.get("/clients/{client_id}/documents/{aid}")
def clients_document(client_id: str, aid: str) -> Dict[str, Any]:
    a = store.get_attachment(aid)
    if not a or not any(d["id"] == aid for d in store.list_documents(client_id, 1000)):
        raise HTTPException(status_code=404, detail="No such document for this client.")
    return a


@router.get("/clients/{client_id}/activity")
def clients_activity(client_id: str, limit: int = 200) -> Dict[str, Any]:
    """Everything that happened for a client, newest first: audit entries (who changed what), analyses, AI work,
    proposed and decided changes, documents and copilot conversations."""
    if store.get_client(client_id) is None:
        raise HTTPException(status_code=404, detail="No such client.")
    return {"audit": store.list_audit(client_id, limit), "runs": store.list_runs(client_id, 100),
            "ai": [{k: v for k, v in r.items() if k != "result"} | {"headline": _headline(r)}
                   for r in store.client_ai(client_id, None, limit)],
            "actions": store.action_list(client_id, None, limit), "documents": store.list_documents(client_id),
            "conversations": store.sessions_for_client(client_id)}


def _headline(r: Dict[str, Any]) -> str:
    res = r.get("result") or {}
    a = r.get("args") or {}
    for k in ("what_if", "interpretation", "headline", "summary", "answer", "verdict"):
        v = res.get(k) if isinstance(res, dict) else None
        if isinstance(v, str) and v.strip():
            return v.strip()[:240]
    return str(a.get("text") or a.get("question") or r.get("task"))[:240]


@router.get("/actions")
def actions_list(client_id: Optional[str] = None, status: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    return store.action_list(client_id, status, min(limit, 500))


@router.get("/actions/{aid}")
def actions_get(aid: str) -> Dict[str, Any]:
    a = store.action_get(aid)
    if a is None:
        raise HTTPException(status_code=404, detail="No such action.")
    return a


@router.post("/actions/{aid}/approve")
def actions_approve(aid: str, x_actor: Optional[str] = Header(None)) -> Dict[str, Any]:
    from agent import actions as acts
    try:
        return acts.approve(aid, _actor(x_actor))
    except KeyError:
        raise HTTPException(status_code=404, detail="No such action.")


@router.post("/actions/{aid}/decline")
def actions_decline(aid: str, x_actor: Optional[str] = Header(None)) -> Dict[str, Any]:
    from agent import actions as acts
    try:
        return acts.decline(aid, _actor(x_actor))
    except KeyError:
        raise HTTPException(status_code=404, detail="No such action.")
