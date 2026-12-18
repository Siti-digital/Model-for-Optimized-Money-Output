"""Regression tests for two defects found by the independent evaluation (evaluation/):

F1  An underfunded client (spending above what the assets support) made Owl's withdrawal plan infeasible and the
    whole analysis raised instead of answering. Now Owl's strategy is dropped (and reported) and the run completes.
F2  When no plan met the success target, the fallback ranked every plan, including plans outside the client's risk
    limits, so a conservative client could be shown a portfolio above their volatility cap and equity range. Now the
    fallback ranks only plans inside the limits.

The client is the Boston College CRR advisor survey's baseline couple (65, retired, $350,000, $2,000/month Social
Security, $4,500/month spending), at the most conservative profile.

Run from the repo root:  python3 -m unittest tests.test_fallback_fixes -v   (one small pipeline run, a minute or two)
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))


def survey_couple(level: int):
    import personas as pz
    from risk import PROFILES
    d, _ = pz.load(None, set())
    _, _, band, eq, (c, g, s) = PROFILES[level - 1]
    d.update({"age": 65, "retirement_age": 65, "horizon_age": 95, "annual_spending_real": 54_000, "state": "TX",
              "state_tax_rate": 0.0, "filing_status": "married_joint", "annual_income": 0,
              "annual_401k_contribution": 0, "employer_match": 0, "social_security_fra_benefit": 16_000,
              "ss_claim_age": 64, "spouse": {"age": 65, "social_security_fra_benefit": 8_000, "ss_claim_age": 64},
              "db_pension": None, "heir_tax_rate": 0.0, "risk_answers": None, "risk_level": level,
              "min_volatility": band[0], "max_volatility": band[1], "equity_min": eq[0], "equity_max": eq[1],
              "max_commodity_weight": c, "max_gold_weight": g, "max_single_commodity_weight": s,
              "current_portfolio": [
                  {"product_id": "CASH", "value": 175_000, "cost_basis": 175_000, "account": "taxable"},
                  {"product_id": "CASH", "value": 175_000, "cost_basis": 175_000, "account": "trad_ira"}]})
    d.pop("proposed_portfolio", None)
    return d


class UnderfundedConservativeClient(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import pipeline_trace as pt
        from cma import load_universe
        items, ov, mk = load_universe()
        cls.persona = pt.persona_from_dict(survey_couple(1))
        cls.tr = pt.build_trace(cls.persona, pt.products_from_list(items), n_paths=300, correlations=ov, market=mk,
                                step3={"resample": 0})  # F1: this used to raise RuntimeError("Owl did not solve ...")

    def test_runs_and_reports_why(self):
        v = self.tr["evaluator"]["verdict"]
        self.assertEqual(v["verdict"], "no_plan_meets_target")
        self.assertIn("within the client's risk limits", v["reason"])
        try:
            from owl_bridge import owl_available
            if owl_available():
                self.assertTrue(self.tr["optimizer"]["owl_dropped"])
                self.assertNotIn("owl", self.tr["optimizer"]["policy_levers"]["withdrawal_strategies"])
        except ImportError:
            pass

    def test_fallback_keeps_risk_limits(self):  # F2: level 1 = volatility at most 8%, equity 15-35%
        rec = self.tr["recommendation"]
        best = self.tr["engine"][rec["best_id"]]
        self.assertLessEqual(best["volatility"], 0.08 + 1e-6)
        cand = next(c for c in self.tr["optimizer"]["candidates"] if c["id"] == rec["best_id"])
        products = {p["id"]: p for p in self.tr["inputs"]["products"]}
        w = self.persona.current_weights() if cand["is_ci"] else cand["weights"]
        eq = sum(v * (1.0 if products[k]["asset_class"] == "equity" else 0.6 if products[k]["asset_class"] == "balanced"
                      else 0.0) for k, v in w.items())
        self.assertGreaterEqual(eq, 0.15 - 1e-6)
        self.assertLessEqual(eq, 0.35 + 1e-6)


if __name__ == "__main__":
    unittest.main()
