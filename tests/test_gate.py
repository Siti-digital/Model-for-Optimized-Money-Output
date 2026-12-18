from fastapi.testclient import TestClient
import hashlib


def test_gate_blocks_api_until_code(monkeypatch):
    monkeypatch.setenv("MOMO_GATE", "on")
    monkeypatch.setenv("MOMO_GATE_SHA256", hashlib.sha256(b"TESTCODE").hexdigest())
    from api import gate
    from api.server import app
    gate._fails.clear()

    c = TestClient(app)
    assert c.get("/api/health").status_code == 200
    assert c.get("/api/personas").status_code == 401
    assert c.get("/api/gate/status").json() == {"unlocked": False}
    r = c.post("/api/gate", json={"text": "hello"}).json()
    assert r["unlocked"] is False and r["say"]
    assert c.post("/api/gate", json={"text": "test code"}).json() == {"unlocked": True}
    assert "TESTCODE" not in (c.cookies.get(gate.COOKIE) or "").upper()  # the cookie holds a token, not the code
    assert c.get("/api/gate/status").json() == {"unlocked": True}
    assert c.get("/api/personas").status_code == 200
    c.post("/api/gate/lock")
    assert c.get("/api/personas").status_code == 401


def test_gate_limits_wrong_guesses(monkeypatch):
    monkeypatch.setenv("MOMO_GATE", "on")
    monkeypatch.setenv("MOMO_GATE_SHA256", hashlib.sha256(b"TESTCODE").hexdigest())
    from api import gate
    from api.server import app
    gate._fails.clear()
    c = TestClient(app)
    for _ in range(gate.MAX_FAILS):
        assert c.post("/api/gate", json={"text": "wrong"}).status_code == 200
    assert c.post("/api/gate", json={"text": "wrong"}).status_code == 429
    assert c.post("/api/gate", json={"text": "TESTCODE"}).status_code == 429  # locked out for the window
    gate._fails.clear()
