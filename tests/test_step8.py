"""Tests for step 8: action calendar, alternatives, sensitivity, monitoring, disclosures, client report; and the
step 7 evaluator settings as they reach the trace.

Run from the repo root:  python3 -m unittest tests.test_step8 -v   (one small pipeline run, about 30 seconds)
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import pipeline_trace as pt  # noqa: E402
from cma import load_universe  # noqa: E402
from models import persona_from_dict  # noqa: E402


class Step8Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        items, ov, mk = load_universe()
        cls.persona = persona_from_dict(json.loads((ROOT / "data" / "persona.json").read_text()))
        cls.trace = pt.build_trace(cls.persona, pt.products_from_list(items), n_paths=300, correlations=ov, market=mk,
                                   step3={"resample": 0, "stability": False})
        cls.rec = cls.trace["recommendation"]

    def test_no_step8_error(self):
        self.assertNotIn("step8_error", self.rec)

    def test_calendar_covers_every_decision(self):
        cal = self.rec["calendar"]
        ages = [r["age"] for r in cal]
        self.assertEqual(ages, sorted(ages))
        texts = " ".join(i["text"] for r in cal for i in r["items"])
        cand = next(c for c in self.trace["optimizer"]["candidates"] if c["id"] == self.rec["best_id"])
        pol = cand["policy"]
        self.assertIn(f"Client claims Social Security at {pol['ss_claim_age']}", texts)
        self.assertIn("Required minimum distributions start", texts)
        self.assertIn("Enroll in Medicare", texts)
        if self.persona.db_pension:
            self.assertTrue(any(i["kind"] == "pension" for r in cal for i in r["items"]))

    def test_alternatives_include_keeping_today(self):
        roles = [a["role"] for a in self.rec["alternatives"]]
        self.assertEqual(roles[0], "recommended")
        self.assertIn("keep today's plan", roles)
        self.assertTrue(all(a["ce"] is not None for a in self.rec["alternatives"]))

    def test_disclosures_follow_finra_2214(self):
        d = " ".join(self.rec["disclosures"]).lower()
        for needed in ("hypothetical", "not guarantees", "methodology", "assumptions", "limitations",
                       "vary with each use and over time", "investments considered"):
            self.assertIn(needed, d)

    def test_sensitivity_and_monitoring(self):
        self.assertTrue(any("risk aversion" in t for t in self.rec["sensitivity"]))
        self.assertTrue(any("Rebalance" in t for t in self.rec["monitoring"]))

    def test_client_report_is_self_contained(self):
        h = self.rec["client_report_html"]
        self.assertTrue(h.startswith("<!doctype html>"))
        self.assertNotIn("<script", h.lower())
        self.assertNotIn("http://", h)
        self.assertIn("Important information", h)

    def test_balance_sheet(self):
        b = self.trace["inputs"]["balance_sheet"]
        self.assertNotIn("error", b)
        self.assertAlmostEqual(b["assets_total"], sum(b["assets"].values()), places=6)
        self.assertLessEqual(b["assets_total_expected"], b["assets_total"] + 1e-6)  # survival weights are <= 1
        self.assertLess(b["liabilities_expected"], b["liabilities"])
        self.assertAlmostEqual(b["funded_ratio"], b["assets_total"] / b["liabilities"], places=9)
        self.assertGreater(b["guaranteed_coverage"], 0)
        self.assertIn("household balance sheet", self.rec["client_report_html"].lower())

    def test_backtest_uses_the_simulation_fee(self):
        bt = self.trace.get("backtest") or {}
        if "config" in bt:
            self.assertAlmostEqual(bt["config"]["advisory_fee"], self.persona.advisory_fee)
            self.assertIn("CI", bt["config"]["advisory_applies_to"])

    def test_evaluator_settings_reach_the_trace(self):
        ev = self.trace["evaluator"]
        self.assertEqual(ev["metric"], "ce_spending")
        self.assertEqual(ev["tie_rule"]["tie_test"], "paired")
        self.assertEqual(ev["tie_rule"]["tie_break"], "risk_fit")
        g = ev["verdict"]["ce_gain_by_gamma"]
        self.assertEqual(set(g), {"1.0", "2.0", "3.0", "5.0"})


if __name__ == "__main__":
    unittest.main()
