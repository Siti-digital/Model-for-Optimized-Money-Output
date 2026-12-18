import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.server import app

ROOT = Path(__file__).resolve().parent.parent
client = TestClient(app)


def test_defaults_keep_old_keys_and_list_personas():
    d = client.get("/api/defaults").json()
    assert {"persona", "products", "correlations", "states", "personas"} <= set(d)
    assert len(d["personas"]) >= 5


def test_run_default_shape_unchanged():
    d = client.get("/api/defaults").json()
    r = client.post("/api/run", json={"persona": d["persona"], "products": d["products"],
                                      "correlations": d["correlations"], "n_paths": 200, "step": 0.25})
    assert r.status_code == 200
    body = r.json()
    assert {"meta", "inputs", "optimizer", "engine", "evaluator", "recommendation"} <= set(body)
    assert "verdict" not in body and "provenance" not in body


def test_run_analysis_adds_verdict_models_backtest_risk_provenance():
    r = client.post("/api/run", json={"persona_id": "preretiree_55_fl_annuity", "n_paths": 200, "step": 0.25,
                                      "analysis": True})
    assert r.status_code == 200, r.text
    b = r.json()
    for k in ("verdict", "models", "backtest", "risk", "provenance"):
        assert k in b, k
    v = b["verdict"]
    assert v["verdict"] in ("switch", "partial", "retain") and v["flip_conditions"] is not None
    assert v["proposed"] and v["proposed_verdict"] in ("switch", "retain")
    assert b["provenance"]["series"] and b["provenance"]["assumptions"]
    json.dumps(b)  # fully serialisable


def test_backtest_endpoint_uses_proposal_and_discloses():
    r = client.post("/api/backtest", json={"persona_id": "reference_2_3", "windows": [1, 3]})
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["guardrail"] and b["held_aside"]["weights"].get("ALT")  # no history, unchanged -> set aside
    assert "1y" in b["windows"] and "since_2018_formation" in b["windows"]


def test_sources_endpoint():
    s = client.get("/api/data/sources").json()
    assert s["manifest"]["series"] and s["yahoo_gate"]["accepted"] and s["official"]["sources"]
    txt = json.dumps(s)
    assert "api_key=" not in txt.lower()
