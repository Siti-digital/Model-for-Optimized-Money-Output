"""The firm database (client book, run history, audit), the ticker resolver, and the HTTP routes. Runs on a throwaway
SQLite file; the same code runs on Postgres (Neon) when DATABASE_URL is set."""
import pytest


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("FIRM_DB", str(tmp_path / "firm.db"))
    from firm import store as s
    s.reset_engine()
    yield s
    s.reset_engine()


PERSONA = {"name": "A", "age": 60, "retirement_age": 65, "state": "TX",
           "current_portfolio": [{"product_id": "EQ", "value": 100000, "account": "taxable"},
                                 {"product_id": "BD", "value": 50000, "account": "ira"}]}


def test_client_lifecycle_and_audit(store):
    c = store.create_client("Maria Lopez", PERSONA, notes="first meeting", actor="advisor")
    assert c["name"] == "Maria Lopez" and c["persona"]["name"] == "Maria Lopez"
    assert store.list_clients()[0]["total_value"] == 150000
    c = store.update_client(c["id"], {"persona_patch": {"age": 61}}, actor="assistant")
    assert c["persona"]["age"] == 61
    store.update_client(c["id"], {"status": "archived"})
    assert store.list_clients() == [] and len(store.list_clients(status="archived")) == 1
    assert store.list_clients("lopez", "all")[0]["id"] == c["id"]
    acts = [(a["actor"], a["action"]) for a in store.list_audit(c["id"])]
    assert ("assistant", "client.update") in acts and ("advisor", "client.create") in acts
    changed = [a for a in store.list_audit(c["id"]) if a["actor"] == "assistant"][0]["detail"]["changed"]
    assert "age" in changed
    with pytest.raises(ValueError):
        store.update_client(c["id"], {"status": "gone"})
    with pytest.raises(ValueError):
        store.create_client("", {})


def test_runs_survive_and_link_to_client(store):
    from datetime import timedelta
    c = store.create_client("B", PERSONA)
    store.create_run("r1", {"n_paths": 200, "policy": {"enabled": False}}, client_id=c["id"], source="assistant")
    store.run_started("r1")
    trace = {"recommendation": {"best_id": "x"}, "meta": {"n_paths": 200}}
    store.run_done("r1", trace, 12.5)
    r = store.get_run("r1", with_trace=True, with_request=True)
    assert r["status"] == "done" and r["trace"] == trace and r["request"]["n_paths"] == 200
    assert r["settings"]["policy_enabled"] is False and r["source"] == "assistant"
    assert store.list_clients()[0]["last_run"]["id"] == "r1" and store.list_clients()[0]["n_runs"] == 1
    # a run cut off by a restart is marked interrupted, not left "running" for ever
    store.create_run("r2", {"n_paths": 10}, client_id=c["id"])
    store.run_started("r2")
    assert store.mark_interrupted(store.now() + timedelta(seconds=1)) == 1
    assert store.get_run("r2")["status"] == "interrupted"
    # deleting the client keeps its analyses, unlinked
    store.delete_client(c["id"])
    assert store.get_run("r1")["client_id"] is None
    # an unknown client id is dropped rather than failing the run
    store.create_run("r3", {}, client_id="nope")
    assert store.get_run("r3")["client_id"] is None
    assert store.patch_run("r3", {"label": "base case", "starred": True})["starred"] is True
    assert store.delete_run("r3") and store.get_run("r3") is None


def test_seed_only_when_empty(store):
    assert store.seed_clients([(PERSONA, []), ({**PERSONA, "name": "S2"}, [])]) == 2
    assert store.seed_clients([(PERSONA, [])]) == 0
    assert all("sample" in c["tags"] for c in store.list_clients())


def test_sessions_and_events(store):
    store.session_save({"id": "s1", "kind": "copilot", "title": "t", "turns": []})
    assert store.session_load("s1")["kind"] == "copilot"
    assert [s["id"] for s in store.session_list("copilot")] == ["s1"] and store.session_list("catalogue") == []
    store.event_append("run1", {"type": "start"})
    store.event_append("run1", {"type": "done"})
    assert [e["type"] for e in store.event_read("run1")] == ["start", "done"] and store.event_exists("run1")


def test_ticker_resolution():
    from firm.holdings import map_holdings, resolve
    products = [{"id": "SCHB", "name": "US total market", "representative_fund": "Schwab US Broad Market ETF (SCHB)"},
                {"id": "AGG", "name": "US aggregate bonds", "representative_fund": "iShares Core US Aggregate Bond ETF"}]
    assert resolve("schb", products)["product_id"] == "SCHB"
    r = resolve("VTI", products)
    assert r["product_id"] == "SCHB" and "VTI" in r["note"]
    assert resolve("ZZZZ", products, "aggregate bond fund")["suggestions"][0]["id"] == "AGG"
    m = map_holdings([{"ticker_or_id": "VTI", "value": 1000, "account": "roth"}, {"ticker": "ZZZZ", "value": 5}], products)
    assert m["holdings"] == [{"product_id": "SCHB", "value": 1000.0, "account": "roth", "cost_basis": 1000.0}]
    assert m["unmapped"][0]["holding"] == "ZZZZ"


def test_routes(store):
    from fastapi.testclient import TestClient
    from api.server import app
    tc = TestClient(app)
    assert tc.get("/api/firm/status").json()["backend"] == "sqlite"
    r = tc.post("/api/clients", json={"name": "Route Client"}, headers={"X-Actor": "assistant"})
    assert r.status_code == 200, r.text
    cid = r.json()["id"]
    assert tc.get(f"/api/clients/{cid}").json()["name"] == "Route Client"
    inp = tc.get(f"/api/clients/{cid}/inputs").json()
    assert inp["persona"]["name"] == "Route Client" and inp["products"] and inp["policy_override"] is False
    assert tc.patch(f"/api/clients/{cid}", json={"notes": "n"}).json()["notes"] == "n"
    assert tc.get(f"/api/clients/{cid}/runs").json() == []
    assert tc.get("/api/audit").json()[0]["actor"] in ("advisor", "assistant")
    assert tc.get("/api/clients/missing").status_code == 404
    assert tc.post("/api/clients", json={"name": ""}).status_code == 422
    assert tc.delete(f"/api/clients/{cid}").status_code == 200


def test_isolated_run_reports_errors():
    """An analysis runs in its own process; a bad request comes back as an error, not a hang."""
    from api.run_worker import RunFailed, run_isolated
    with pytest.raises(RunFailed) as e:
        run_isolated({"persona": {"name": "x"}, "products": [], "n_paths": 10}, lambda p: None)
    assert e.value.code in (422, 500)


def test_proposed_actions_change_nothing_until_approved(store):
    from agent import actions as acts
    from api.firm_routes import template_persona
    full = {k: v for k, v in template_persona(None)[0].items() if not k.startswith("_")}
    c = store.create_client("Ann Lee", {**full, "age": 60})
    a = store.action_create("update_client", {"client_id": c["id"], "changes": {"age": 63}}, "Update Ann Lee: Age",
                            {"changes": [{"field": "Age", "from": 60, "to": 63}]}, client_id=c["id"], session_id="s1")
    assert a["status"] == "pending" and store.get_client(c["id"])["persona"]["age"] == 60
    assert store.list_clients()[0]["pending_actions"] == 1
    out = acts.approve(a["id"])
    assert out["action"]["status"] == "done" and out["ui"][0]["kind"] == "client_changed"
    assert store.get_client(c["id"])["persona"]["age"] == 63
    assert acts.approve(a["id"])["action"]["status"] == "done"          # approving twice does nothing more
    b = store.action_create("delete_client", {"client_id": c["id"]}, "Delete", client_id=c["id"])
    assert acts.decline(b["id"])["action"]["status"] == "declined" and store.get_client(c["id"]) is not None
    bad = store.action_create("update_client", {"client_id": c["id"], "changes": {"filing_status": "nonsense", "age": "x"}}, "bad", client_id=c["id"])
    assert acts.approve(bad["id"])["action"]["status"] == "failed"
    kinds = [x["action"] for x in store.list_audit(c["id"])]
    assert "action.done" in kinds and "action.declined" in kinds and "action.propose" in kinds


def test_documents_and_settings_belong_to_the_client(store):
    c = store.create_client("Doc Client", PERSONA)
    d = store.save_attachment("statement.pdf", "pdf", "application/pdf", 10, "VTI 1000", client_id=c["id"])
    store.save_attachment("other.txt", "text", "text/plain", 3, "x")
    assert [x["name"] for x in store.list_documents(c["id"])] == ["statement.pdf"] and d["client_id"] == c["id"]
    assert store.unlink_document(c["id"], d["id"]) and store.list_documents(c["id"]) == []
    store.update_client(c["id"], {"settings": {"policy_on": False}})
    assert store.get_client(c["id"])["settings"] == {"policy_on": False}


def test_client_product_overrides(store):
    from fastapi.testclient import TestClient
    from api.server import app
    tc = TestClient(app)
    cid = tc.post("/api/clients", json={"name": "Shelf Client"}).json()["id"]
    p0 = tc.get(f"/api/clients/{cid}/inputs").json()["products"][0]
    tc.patch(f"/api/clients/{cid}", json={"products": [{**p0, "open_to_new_money": False}]})
    prods = tc.get(f"/api/clients/{cid}/inputs").json()["products"]
    assert [p for p in prods if p["id"] == p0["id"]] == [{**p0, "open_to_new_money": False}]
    assert len(prods) == len({p["id"] for p in prods})
    act = tc.get(f"/api/clients/{cid}/activity").json()
    assert set(act) >= {"audit", "runs", "ai", "actions", "documents", "conversations"}


def test_profile_changed_follows_the_profile_not_other_edits(store):
    c = store.create_client("Hash Client", PERSONA)
    store.create_run("h1", {"persona": {**PERSONA, "name": "other", "age": 60.0}}, client_id=c["id"])
    assert store.list_clients()[0]["profile_changed"] is False
    store.update_client(c["id"], {"notes": "met today", "settings": {"policy_on": True}})
    assert store.list_clients()[0]["profile_changed"] is False      # notes and settings are not the profile
    store.update_client(c["id"], {"persona_patch": {"age": 61}})
    assert store.list_clients()[0]["profile_changed"] is True


def test_audit_and_runs_come_a_page_at_a_time(store):
    from fastapi.testclient import TestClient
    from api.server import app
    c = store.create_client("Paged", PERSONA)
    for i in range(7):
        store.update_client(c["id"], {"notes": f"n{i}"})
    store.audit("advisor", "document.add", client_id=c["id"], detail={"name": "s.pdf"})
    for i in range(5):
        store.create_run(f"r{i}", {"persona": PERSONA}, client_id=c["id"])
    every = store.list_audit(c["id"], 100)
    assert store.count_audit(c["id"]) == len(every) >= 9
    page2 = store.list_audit(c["id"], 3, 3)
    assert [a["id"] for a in page2] == [a["id"] for a in every[3:6]]
    assert store.count_audit(c["id"], "documents") == 1 and store.list_audit(c["id"], 10, 0, "documents")[0]["action"] == "document.add"
    assert all(a["action"].startswith(("client.", "action.")) for a in store.list_audit(c["id"], 50, 0, "changes"))
    assert store.count_runs(c["id"]) == 5 and len(store.list_runs(c["id"], 2, offset=4)) == 1
    tc = TestClient(app)
    r = tc.get(f"/api/audit?client_id={c['id']}&limit=2&offset=2")
    assert r.headers["X-Total-Count"] == str(len(every)) and [a["id"] for a in r.json()] == [a["id"] for a in every[2:4]]
    r = tc.get(f"/api/clients/{c['id']}/runs?limit=2&offset=2")
    assert r.headers["X-Total-Count"] == "5" and len(r.json()) == 2


def test_saved_runs_get_the_yearly_return_in_their_summary(store):
    tr = {"recommendation": {"best_id": "b", "ci_id": "c"}, "optimizer": {"candidates": [{"id": "b", "label": "Mix"}]},
          "engine": {"b": {"success_probability": 0.9, "annualised_return": {"median": 0.061}},
                     "c": {"success_probability": 0.8, "expected_net_return": 0.055}}}
    s = store.summarize_trace(tr)
    assert s["return"] == 0.061 and s["return_current"] == 0.055
    store.create_run("old", {"persona": PERSONA})
    store.run_done("old", tr, 1.0)
    from sqlalchemy import update
    with store.engine().begin() as c:  # a run saved before the field existed
        c.execute(update(store.runs).where(store.runs.c.id == "old").values(summary={"success": 0.9}))
    assert store.backfill_summaries() == 1 and store.get_run("old")["summary"]["return"] == 0.061
    assert store.backfill_summaries() == 0
