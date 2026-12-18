"""Tests for the AI layer (src/ai/) without the model: the number checker, the run digest, the rule-based red flags
and compliance checks, an engine what-if, the API's error paths, and a feature with the model replaced by a stub
(so invented numbers must be caught).

Run from the repo root:  python3 -m unittest tests.test_ai -v   (one small pipeline run, about a minute)
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from ai import checker, digest, features as F, whatif  # noqa: E402


class CheckerTest(unittest.TestCase):
    def test_numbers_must_come_from_the_run(self):
        pool = checker.allowed({"ce": 146041, "gain": 31.2, "p10": 987006, "share": 0.25, "text": "costs $9,193"})
        ok = checker.check("Risk-adjusted spending of $146,041 a year, 31.2% more; bad case about $1.0M; MBS is 25%; "
                           "switching costs $9,193; there are 8 steps.", pool)
        self.assertTrue(ok["verified"], ok)
        bad = checker.check("It will earn 17.3% and leave $123,456; bad case $1.1M.", pool)
        self.assertFalse(bad["verified"])
        self.assertEqual(set(bad["unmatched"]), {"17.3%", "$123,456", "$1.1M"})

    def test_compliance_phrases(self):
        self.assertEqual(F.compliance_rules("Results are hypothetical and not guarantees. Key assumptions and risks: ..."), [])
        found = {r["finding"][:20] for r in F.compliance_rules("This plan will earn 8% and is guaranteed. Risk-free.")}
        self.assertTrue(any("guarantee" in f for f in found))
        self.assertTrue(any("promise" in f for f in found))


class RunTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import personas as pz
        import pipeline_trace as pt
        from cma import load_universe
        items, ov, mk = load_universe()
        d, _ = pz.load(None, set())
        cls.tr = pt.build_trace(pt.persona_from_dict(d), pt.products_from_list(items), n_paths=300, correlations=ov,
                                market=mk, step3={"resample": 0})

    def test_digest_is_compact_and_complete(self):
        d = digest.build(self.tr)
        self.assertLess(len(json.dumps(d)), 40_000)
        for k in ("client", "recommended", "current", "verdict", "reason", "validation", "alternatives", "tied_plans"):
            self.assertIn(k, d)
        self.assertEqual(d["client"]["spouse"]["age"], 48)

    def test_red_flags_and_consistency_rules(self):
        d = digest.build(self.tr)
        flags = F.red_flags(self.tr, d)
        self.assertIsInstance(flags, list)
        p = dict(self.tr["inputs"]["persona"])
        p["annual_spending_real"] = p["annual_income"]
        rules = {r["rule"] for r in F.consistency_rules(p, {x["id"]: x for x in self.tr["inputs"]["products"]})}
        self.assertIn("spending_vs_income", rules)

    def test_whatif_runs_on_the_engine(self):
        r = whatif.run(self.tr, "spending", {"annual_spending": 70_000})
        self.assertIn("recommended", r["results"])
        self.assertIn("current", r["results"])
        bad = whatif.run(self.tr, "delete_everything", {})
        self.assertIn("error", bad)
        cap = whatif.run(self.tr, "retirement_choice", {"roth_conversion_bracket": 0.5})
        self.assertIn("error", cap)

    def test_narrator_with_a_stub_model_flags_invented_numbers(self):
        from ai import llm
        real = llm.chat_json
        d = digest.build(self.tr)
        good = d["recommended"]["risk_adjusted_spending_per_year"]
        answers = iter([
            {"headline": f"Spending rises to ${good:,} a year and returns 99.9% guaranteed.", "steps": [], "watch_outs": []},
            {"headline": f"Spending rises to ${good:,} a year.", "steps": [], "watch_outs": []},
        ])
        llm.chat_json = lambda *a, **k: next(answers)
        try:
            r = F.narrate(self.tr)
        finally:
            llm.chat_json = real
        self.assertTrue(r["check"]["verified"], r["check"])  # the retry removed the invented 99.9%
        self.assertIn(f"{good:,}", r["answer"]["headline"])


class APITest(unittest.TestCase):
    def test_ai_endpoints_validate(self):
        try:
            from fastapi.testclient import TestClient
        except ImportError:
            self.skipTest("fastapi test client unavailable")
        import api.server as srv
        c = TestClient(srv.app)
        self.assertEqual(c.post("/api/ai/start", json={"task": "nope"}).status_code, 422)
        self.assertEqual(c.post("/api/ai/start", json={"task": "narrate", "run": "missing"}).status_code, 404)
        self.assertEqual(c.get("/api/ai/doesnotexist").status_code, 404)


if __name__ == "__main__":
    unittest.main()


def test_whatif_refuses_arguments_it_does_not_understand():
    from ai.whatif import check_args
    assert "unknown argument" in check_args("retirement_choice", {"retire_at": 68})
    assert "missing" in check_args("shift", {"percent": 15})
    assert "no change" in check_args("scenario", {})
    assert check_args("retire_at", {"retirement_age": 62}) is None
    assert check_args("shift", {"to_product_id": "BD", "percent": 15, "from": "stocks"}) is None


def test_tool_calls_written_as_text_are_recovered():
    from agent.textcalls import parse
    text = ("I will update the retirement age.\n<function=update_client>\n<parameter=client_id>\nabc\n</parameter>\n"
            "<parameter=changes>\n{\"retirement_age\": 62}\n</parameter>\n</function>\n</tool_call>")
    rest, calls = parse(text, {"update_client": ["client_id", "changes"]})
    assert rest == "I will update the retirement age."
    assert calls[0]["name"] == "update_client" and calls[0]["args"] == {"client_id": "abc", "changes": {"retirement_age": 62}}
    assert parse("<function=nope><parameter=x>1</parameter></function>", {"update_client": []})[1] == []
    assert parse("plain answer", {"update_client": []}) == ("plain answer", [])
