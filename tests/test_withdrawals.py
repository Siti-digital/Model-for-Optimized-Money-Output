"""Tests for the retirement withdrawal module (src/withdrawals.py) inside the engine.

Run from the repo root:  python3 -m unittest tests.test_withdrawals -v
"""
from __future__ import annotations

import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from cma import load_universe  # noqa: E402
from engine import correlation_matrix, evaluate, make_shocks  # noqa: E402
from models import Candidate, Policy, persona_from_dict  # noqa: E402
from optimizer import policies, policy_options  # noqa: E402
from pipeline_trace import products_from_list  # noqa: E402
from risk import apply_risk_profile  # noqa: E402
from tax import rmd_factor, rmd_start_age  # noqa: E402
from withdrawals import GUARDRAIL_DEFAULTS, STRATEGIES  # noqa: E402

N = 300
STRATS = ["taxable_first", "bracket_12", "bracket_22"]


def reference(**kw):
    d = json.loads((ROOT / "data" / "persona.json").read_text())
    d.pop("_note", None)
    # the spending rules themselves: no health-care growth on top (tested in tests/test_step6.py)
    d.update({"healthcare_share": 0.0, "healthcare_excess_inflation": 0.0})
    d.update(kw)
    p = persona_from_dict(d)
    apply_risk_profile(p)
    return p


class WithdrawalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        items, overrides, _ = load_universe()
        cls.products = products_from_list(items)
        cls.order = list(cls.products)
        cls.corr = correlation_matrix(cls.products, cls.order, overrides)

    def run_plan(self, persona, strategy, conv=None, lump=False, seed=11, weights=None):
        years = persona.horizon_age - persona.age
        shocks = make_shocks(len(self.order), years, N, seed=seed, corr=self.corr)
        pol = Policy(ss_claim_age=persona.ss_claim_age, db_election="lump_sum" if lump else "annuity",
                     roth_conversion_bracket=conv, withdrawal=strategy)
        w = weights or {"EQ": 0.5, "BD": 0.5}
        cand = Candidate("t", w, pol, mix="t")
        r, paths = evaluate(persona, self.products, cand, shocks, self.order, self.corr, detail=True)
        return r, paths, r.extra["detail"]

    # ---------------------------------------------------------------- determinism

    def test_same_inputs_identical_tax_and_balances(self):
        p = reference()
        for s in STRATS:
            with self.subTest(strategy=s):
                _, pa, da = self.run_plan(p, s)
                _, pb, db = self.run_plan(p, s)
                np.testing.assert_array_equal(pa, pb)
                for k in ("tax", "bal_taxable", "bal_401k", "bal_ira", "bal_roth", "taxable", "trad_401k", "roth"):
                    np.testing.assert_array_equal(da[k], db[k], err_msg=k)

    # ---------------------------------------------------------------- RMDs

    def test_rmds_always_met(self):
        p = reference(age=68, retirement_age=65, horizon_age=95, ss_claim_age=70, annual_income=0,
                      annual_401k_contribution=0, employer_match=0)
        start = rmd_start_age(p.age)
        self.assertEqual(start, 73)
        for s in STRATS:
            for conv in (None, 0.22):
                with self.subTest(strategy=s, conversion=conv):
                    _, _, d = self.run_plan(p, s, conv=conv)
                    for t in range(d["tax"].shape[1]):
                        age = p.age + t
                        req401, reqira = d["rmd_401k_required"][:, t], d["rmd_ira_required"][:, t]
                        if age < start:
                            self.assertTrue(np.all(req401 == 0) and np.all(reqira == 0))
                            continue
                        f = rmd_factor(age)
                        np.testing.assert_allclose(req401, d["start_401k"][:, t] / f, rtol=1e-12)
                        np.testing.assert_allclose(reqira, d["start_ira"][:, t] / f, rtol=1e-12)
                        out401 = d["start_401k"][:, t] - d["bal_401k"][:, t]
                        outira = d["start_ira"][:, t] - d["bal_ira"][:, t]
                        self.assertTrue(np.all(out401 >= req401 - 1e-6), f"401(k) RMD short at {age}")
                        self.assertTrue(np.all(outira >= reqira - 1e-6), f"IRA RMD short at {age}")

    # ---------------------------------------------------------------- ordering

    def test_roth_never_before_taxable_under_taxable_first(self):
        for p in (reference(), reference(annual_spending_real=110000)):
            _, _, d = self.run_plan(p, "taxable_first")
            drew_roth = d["roth"] > 1e-6
            self.assertTrue(np.all(d["bal_taxable"][drew_roth] <= 1e-6),
                            "Roth drawn while the taxable account still had money")
            # also: Traditional money beyond the RMD is used before the Roth
            self.assertTrue(np.all(d["bal_401k"][drew_roth] + d["bal_ira"][drew_roth] <= 1e-6))

    def test_bracket_fill_draws_traditional_earlier(self):
        p = reference()
        rmd_t = rmd_start_age(p.age) - p.age
        _, _, a = self.run_plan(p, "taxable_first")
        _, _, b = self.run_plan(p, "bracket_12")
        trad = lambda d: (d["trad_401k"][:, :rmd_t] + d["trad_ira"][:, :rmd_t]).sum()  # noqa: E731
        taxable = lambda d: d["taxable"][:, :rmd_t].sum()  # noqa: E731
        self.assertGreater(trad(b), trad(a))
        self.assertLess(taxable(b), taxable(a))

    def test_no_traditional_first_before_59_and_a_half(self):
        # retire at 50: bracket-filling must not pull IRA money before 59 1/2 while taxable money is left
        p = reference(age=50, retirement_age=50, annual_income=0, annual_401k_contribution=0, employer_match=0,
                      current_portfolio=[{"product_id": "EQ", "value": 900000, "cost_basis": 900000, "account": "taxable"},
                                         {"product_id": "BD", "value": 500000, "cost_basis": 500000, "account": "trad_ira"}])
        _, _, d = self.run_plan(p, "bracket_22")
        early = 59 - p.age
        has_taxable = d["bal_taxable"][:, :early] > 1e-6
        self.assertTrue(np.all(d["trad_ira"][:, :early][has_taxable] <= 1e-6))

    # ---------------------------------------------------------------- spending rule

    def test_fixed_real_spending_is_constant(self):
        p = reference(spouse=None)  # the rule itself: a single client (a couple's survivor spends less, below)
        _, _, d = self.run_plan(p, "taxable_first")
        ret = d["spending"][:, p.retirement_age - p.age:]
        self.assertTrue(np.all(ret == p.annual_spending_real))

    def test_survivor_spends_the_survivor_share(self):
        p = reference()  # the reference couple
        _, _, d = self.run_plan(p, "taxable_first")
        ret = d["spending"][:, p.retirement_age - p.age:]
        vals = set(np.round(np.unique(ret), 2))
        self.assertTrue(vals <= {round(p.annual_spending_real, 2), round(p.annual_spending_real * p.survivor_spending_share, 2)},
                        f"spending should be the couple's or the survivor's, got {sorted(vals)[:5]}")
        self.assertIn(round(p.annual_spending_real * p.survivor_spending_share, 2), vals)

    def test_guardrails_stay_within_floor_and_ceiling(self):
        p = reference(spending_rule="guardrails", annual_spending_real=90000, spouse=None)
        _, _, d = self.run_plan(p, "taxable_first", weights={"EQ": 0.8, "BD": 0.2})
        ret = d["spending"][:, p.retirement_age - p.age:]
        g = GUARDRAIL_DEFAULTS
        self.assertTrue(np.all(ret >= g["floor"] * 90000 - 1e-6))
        self.assertTrue(np.all(ret <= g["ceiling"] * 90000 + 1e-6))
        self.assertGreater(np.unique(np.round(ret, 2)).size, 1, "guardrails never adjusted spending")

    # ---------------------------------------------------------------- grid dimension

    def test_withdrawal_is_a_grid_dimension(self):
        p = reference()
        o = policy_options(p, True)
        self.assertEqual(o["withdrawal_strategies"][0], "taxable_first")
        self.assertTrue({"bracket_12", "bracket_22"} <= set(o["withdrawal_strategies"]))
        pols = policies(p, True)
        self.assertEqual(len({x.withdrawal for x in pols}), len(o["withdrawal_strategies"]))
        self.assertEqual(pols[0].withdrawal, "taxable_first")
        for s in o["withdrawal_strategies"]:
            self.assertIn(s, STRATEGIES)

    def test_only_one_strategy_without_other_accounts(self):
        p = reference(current_portfolio=[{"product_id": "BD", "value": 500000, "cost_basis": 500000,
                                          "account": "trad_ira"}])
        self.assertEqual(policy_options(p, True)["withdrawal_strategies"], ["taxable_first"])


if __name__ == "__main__":
    unittest.main()


def test_annualised_return_is_compound_and_net_of_fees():
    import numpy as np
    from types import SimpleNamespace as P
    import risk_metrics as rm
    prods = {"A": P(expected_return=0.07, volatility=0.0, expense_ratio=0.01), "B": P(expected_return=0.03, volatility=0.0, expense_ratio=0.0)}
    z = np.zeros((50, 30, 2))
    a = rm.annualised_returns(z, prods, ["A", "B"], {"A": 0.5, "B": 0.5}, fee=0.005)
    assert abs(a["median"] - (0.5 * 0.06 + 0.5 * 0.03 - 0.005)) < 1e-9 and abs(a["mean"] - a["median"]) < 1e-9
    g = rm.annualised_returns(z, prods, ["A", "B"], {"A": 1.0}, glide={"end_weights": {"B": 1.0}, "years": 10})
    assert 0.03 < g["median"] < 0.06  # moves from A to B over ten years
    prods["A"].volatility = 0.2
    rng = np.random.default_rng(1)
    v = rm.annualised_returns(rng.standard_normal((4000, 30, 2)), prods, ["A", "B"], {"A": 1.0})
    assert v["median"] < v["mean"] - 0.01  # volatility drag: compound return below the average return
    assert v["p10"] < v["median"] < v["p90"]
