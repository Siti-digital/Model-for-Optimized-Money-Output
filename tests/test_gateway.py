"""Tests for scripts/ollama_gateway.py: authentication and the endpoint allowlist (no Ollama needed).

Run from the repo root:  python3 -m unittest tests.test_gateway -v
"""
from __future__ import annotations

import importlib.util
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEY = "k" * 40


def load():
    os.environ["OLLAMA_GATEWAY_KEY"] = KEY
    os.environ["OLLAMA_UPSTREAM"] = "http://127.0.0.1:9"  # nothing listens: forwarded calls return 502
    os.environ["ENGINE_UPSTREAM"] = "http://127.0.0.1:9"
    spec = importlib.util.spec_from_file_location("ollama_gateway", ROOT / "scripts" / "ollama_gateway.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["ollama_gateway"] = mod
    spec.loader.exec_module(mod)
    return mod


class GatewayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from starlette.testclient import TestClient
        except ImportError as e:  # pragma: no cover
            raise unittest.SkipTest(f"starlette test client unavailable: {e}")
        cls.c = TestClient(load().app)

    def test_health_is_open(self):
        self.assertEqual(self.c.get("/health").status_code, 200)

    def test_no_or_wrong_key_is_rejected(self):
        self.assertEqual(self.c.get("/api/tags").status_code, 401)
        self.assertEqual(self.c.get("/api/tags", headers={"Authorization": "Bearer wrong"}).status_code, 401)

    def test_model_management_is_blocked(self):
        h = {"Authorization": f"Bearer {KEY}"}
        for method, path in (("POST", "/api/pull"), ("DELETE", "/api/delete"), ("POST", "/api/create"),
                             ("POST", "/api/push"), ("POST", "/api/copy")):
            self.assertEqual(self.c.request(method, path, headers=h).status_code, 403, path)

    def test_allowed_call_is_forwarded(self):
        r = self.c.get("/api/tags", headers={"Authorization": f"Bearer {KEY}"})
        self.assertEqual(r.status_code, 502)  # forwarded; the fake upstream is down

    def test_engine_routes_are_allowlisted(self):
        h = {"Authorization": f"Bearer {KEY}"}
        self.assertEqual(self.c.post("/engine/api/run", headers=h).status_code, 403)  # the synchronous run: no
        self.assertEqual(self.c.get("/engine/api/defaults", headers=h).status_code, 403)
        self.assertEqual(self.c.get("/engine/api/run/abc-../x", headers=h).status_code, 403)
        self.assertEqual(self.c.post("/engine/api/run/start").status_code, 401)  # no key
        os.environ["ENGINE_UPSTREAM"] = "http://127.0.0.1:9"

    def test_short_key_refuses_to_start(self):
        os.environ["OLLAMA_GATEWAY_KEY"] = "short"
        spec = importlib.util.spec_from_file_location("g2", ROOT / "scripts" / "ollama_gateway.py")
        with self.assertRaises(SystemExit):
            spec.loader.exec_module(importlib.util.module_from_spec(spec))
        os.environ["OLLAMA_GATEWAY_KEY"] = KEY


if __name__ == "__main__":
    unittest.main()
