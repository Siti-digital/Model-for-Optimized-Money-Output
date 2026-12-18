"""Changes the assistant proposes and the advisor approves.

The assistant never changes client data on its own. A tool that would change something (a profile field, holdings,
the risk questionnaire, the product shelf, archiving or deleting) checks the change, then records it as a *proposed
action* and shows the advisor an approval card in the chat. Nothing happens until the advisor presses Approve; the
change then runs here, under the advisor's name, and is recorded in the audit log with the action that caused it.

Each executor takes the stored arguments and returns (result, ui_actions): ui_actions tell the page what to refresh.
"""
from __future__ import annotations

import copy
from typing import Any, Callable, Dict, List, Tuple

from firm import store

Result = Tuple[Dict[str, Any], List[Dict[str, Any]]]
EXEC: Dict[str, Callable[[Dict[str, Any], str], Result]] = {}

# profile fields shown with a readable name on the approval card
FIELD_NAMES = {
    "age": "Age", "retirement_age": "Retirement age", "horizon_age": "Plan to age",
    "annual_spending_real": "Yearly spending", "annual_income": "Yearly income", "state": "State",
    "filing_status": "Filing status", "social_security_fra_benefit": "Social Security at full retirement age",
    "ss_claim_age": "Social Security claim age", "annual_401k_contribution": "401(k) contribution",
    "employer_match": "Employer match", "min_success_probability": "Minimum chance of success",
    "max_volatility": "Maximum volatility", "risk_answers": "Risk questionnaire answers",
    "advisory_fee": "Advisory fee", "spouse": "Spouse", "db_pension": "Pension", "name": "Name",
    "current_portfolio": "Holdings", "healthcare_share": "Healthcare share",
    "survivor_spending_share": "Survivor spending share",
}


def executor(kind: str):
    def deco(fn):
        EXEC[kind] = fn
        return fn
    return deco


def persona_diff(old: Dict[str, Any], new: Dict[str, Any]) -> List[Dict[str, Any]]:
    keys = [k for k in dict.fromkeys([*new, *old]) if k != "current_portfolio" and old.get(k) != new.get(k)]
    return [{"field": FIELD_NAMES.get(k, k.replace("_", " ")), "key": k, "from": old.get(k), "to": new.get(k)}
            for k in keys]


def _client(cid: str) -> Dict[str, Any]:
    c = store.get_client(cid)
    if c is None:
        raise LookupError("The client no longer exists.")
    return c


@executor("create_client")
def _create(a: Dict[str, Any], actor: str) -> Result:
    from api.firm_routes import ClientIn, create_client
    c = create_client(ClientIn(name=a["name"], persona=a["persona"], products=a.get("products") or [],
                               notes=a.get("notes") or ""), actor)
    return {"client_id": c["id"], "name": c["name"]}, [{"kind": "clients_changed"},
                                                        {"kind": "open_client", "client_id": c["id"]}]


@executor("update_client")
def _update(a: Dict[str, Any], actor: str) -> Result:
    from api.firm_routes import _check_persona
    c = _client(a["client_id"])
    persona = {**c["persona"], **(a.get("changes") or {})}
    _check_persona(persona)
    patch: Dict[str, Any] = {"persona": persona}
    for k in ("name", "notes", "tags"):
        if a.get(k) is not None:
            patch[k] = a[k]
    c = store.update_client(c["id"], patch, actor)
    return {"saved": True, "client_id": c["id"]}, [{"kind": "client_changed", "client_id": c["id"]}]


@executor("set_holdings")
def _holdings(a: Dict[str, Any], actor: str) -> Result:
    c = _client(a["client_id"])
    c = store.update_client(c["id"], {"persona_patch": {"current_portfolio": a["holdings"]}}, actor)
    return {"saved": True, "total_value": c.get("total_value")}, [{"kind": "client_changed", "client_id": c["id"]}]


@executor("set_risk_answers")
def _risk(a: Dict[str, Any], actor: str) -> Result:
    c = _client(a["client_id"])
    store.update_client(c["id"], {"persona": {**c["persona"], "risk_answers": a["answers"]}}, actor)
    return {"saved": True}, [{"kind": "client_changed", "client_id": c["id"]}]


@executor("set_product_availability")
def _availability(a: Dict[str, Any], actor: str) -> Result:
    from api.firm_routes import client_inputs
    c = _client(a["client_id"])
    prods = {p["id"]: p for p in client_inputs(c["id"])["products"]}
    pid = a["product_id"]
    if pid not in prods:
        raise LookupError(f"{pid} is not in the catalogue.")
    own = [p for p in (c.get("products") or []) if p.get("id") != pid]
    own.append({**prods[pid], "open_to_new_money": bool(a["available"])})
    store.update_client(c["id"], {"products": own}, actor)
    return {"saved": True, "product_id": pid, "available": bool(a["available"])}, [
        {"kind": "client_changed", "client_id": c["id"]}]


@executor("archive_client")
def _archive(a: Dict[str, Any], actor: str) -> Result:
    c = _client(a["client_id"])
    store.update_client(c["id"], {"status": "active" if a.get("restore") else "archived"}, actor)
    return {"status": "active" if a.get("restore") else "archived"}, [{"kind": "clients_changed"}]


@executor("delete_client")
def _delete(a: Dict[str, Any], actor: str) -> Result:
    ok = store.delete_client(a["client_id"], actor)
    if not ok:
        raise LookupError("The client no longer exists.")
    return {"deleted": True}, [{"kind": "clients_changed"}, {"kind": "client_deleted", "client_id": a["client_id"]}]


@executor("delete_run")
def _delete_run(a: Dict[str, Any], actor: str) -> Result:
    if not store.delete_run(a["run_id"], actor):
        raise LookupError("The analysis no longer exists.")
    return {"deleted": True}, [{"kind": "clients_changed"}]


def approve(aid: str, actor: str = "advisor") -> Dict[str, Any]:
    a = store.action_get(aid)
    if a is None:
        raise KeyError(aid)
    if a["status"] != "pending":
        return {"action": a, "ui": []}
    fn = EXEC.get(a["kind"])
    if fn is None:
        return {"action": store.action_decide(aid, "failed", error=f"unknown action {a['kind']}"), "ui": []}
    try:
        result, ui = fn(copy.deepcopy(a["args"]), actor)
    except Exception as e:  # noqa: BLE001
        msg = str(getattr(e, "detail", e))[:400]
        return {"action": store.action_decide(aid, "failed", error=msg, actor=actor), "ui": []}
    return {"action": store.action_decide(aid, "done", result=result, actor=actor), "ui": ui}


def decline(aid: str, actor: str = "advisor") -> Dict[str, Any]:
    a = store.action_get(aid)
    if a is None:
        raise KeyError(aid)
    return {"action": store.action_decide(aid, "declined", actor=actor) if a["status"] == "pending" else a, "ui": []}
