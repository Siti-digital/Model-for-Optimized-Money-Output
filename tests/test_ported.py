"""Tests for the features ported from the team's earlier engine (legacy/): risk metrics, return models, the
mean-CVaR MILP and Black-Litterman, personas, spending rules, advisory fees, risk aversion, validation, provenance.
Adapted from legacy/tests (test_risk, test_scenarios, test_milp, test_personas, test_validation, test_provenance).

Run from the repo root:  python3 -m unittest tests.test_ported -v
"""
from __future__ import annotations

import dataclasses
import json
import subprocess
import sys
import unittest
from pathlib import Path

import numpy as np
from scipy import stats

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import personas as pz  # noqa: E402
import risk_metrics as rm  # noqa: E402
from cma import load_universe  # noqa: E402
from engine import correlation_matrix, evaluate, make_shocks, market_shocks  # noqa: E402
from models import Candidate, Policy, persona_from_dict  # noqa: E402
from pipeline_trace import products_from_list  # noqa: E402


def reference(**kw):
    d, _ = pz.load(None, set())
    d.update(kw)
    return persona_from_dict(d)


class Universe:
    _u = None

    @classmethod
    def get(cls):
        if cls._u is None:
            items, ov, _ = load_universe()
            prods = products_from_list(items)
            order = list(prods)
            cls._u = (items, prods, order, correlation_matrix(prods, order, ov))
        return cls._u


class RiskMetricsTest(unittest.TestCase):
    def test_drawdown_recovery_ulcer(self):
        v = np.array([100, 120, 60, 90, 130])
        self.assertAlmostEqual(rm.max_drawdown(v), -0.5)
        self.assertEqual(rm.recovery_time(v), 2)
        self.assertIsNone(rm.recovery_time(np.array([100, 50, 60])))
        d = np.array([0, 0, -0.5, -0.25, 0])
        self.assertAlmostEqual(rm.ulcer_index(v), float(np.sqrt(np.mean(d ** 2))))

    def test_var_family_and_cvar(self):
        r = stats.norm.rvs(0.005, 0.04, size=200_000, random_state=1)
        p = rm.var_parametric(r)
        self.assertAlmostEqual(p, -(0.005 - 1.6449 * 0.04), delta=0.01 * abs(p))
        self.assertAlmostEqual(rm.var_cornish_fisher(r), p, delta=0.02 * abs(p))
        self.assertAlmostEqual(rm.var_historical(r), p, delta=0.02 * abs(p))
        self.assertGreater(rm.cvar(r), rm.var_historical(r))
        skewed = np.concatenate([r, np.full(4000, -0.25)])
        self.assertGreater(rm.var_cornish_fisher(skewed), rm.var_parametric(skewed))

    def test_sharpe_standard_error(self):
        r = np.random.default_rng(0).normal(0.01, 0.04, 120)
        s = rm.sharpe(r, 0.0, 12)
        self.assertAlmostEqual(s["std_error"], float(np.sqrt((1 + s["sharpe"] ** 2 / 2) / 10)))

    def test_relative_metrics_and_crra(self):
        rb = np.random.default_rng(2).normal(0.007, 0.04, 240)
        r = rb - 0.001
        self.assertAlmostEqual(rm.tracking_difference(r, rb, 12), -0.012)
        self.assertAlmostEqual(rm.tracking_error(r, rb, 12), 0.0, places=12)
        self.assertGreater(rm.sortino(rb, 0.0, 12), rm.sharpe(rb, 0.0, 12)["sharpe"])
        self.assertAlmostEqual(rm.crra_ce(np.full(10, 50_000.0), 3), 50_000)
        self.assertAlmostEqual(rm.crra_ce(np.array([40_000.0, 60_000.0]), 1), float(np.sqrt(40_000 * 60_000)))

    def test_sustainable_spending_bisection(self):
        p = reference()
        self.assertAlmostEqual(rm.sustainable_spending(lambda s: 0.0 if s <= 61_000 else 1.0, p, tol=100), 61_000,
                               delta=150)

    def test_plan_risk_is_sane(self):
        _, prods, order, corr = Universe.get()
        p = reference()
        sh = make_shocks(len(order), 20, 500, seed=3, corr=corr)
        x = rm.plan_risk(sh, prods, order, p.current_weights())
        self.assertGreater(x["cvar95"], x["var95_historical"])
        self.assertLess(x["max_drawdown_p10"], x["max_drawdown_median"])
        self.assertTrue(-1 < x["sharpe"] < 2)  # pooled: a plausible yearly Sharpe ratio


class ReturnModelsTest(unittest.TestCase):
    def test_models_match_the_forecast_mean_and_volatility(self):
        from scenario_models import MODELS, annual_returns
        _, prods, order, corr = Universe.get()
        k = order.index("EQ")
        for m in MODELS:
            with self.subTest(model=m):
                R, meta = annual_returns(m, prods, order, corr, 600, 10, seed=2)
                x = R[:, :, k].ravel()
                self.assertAlmostEqual(float(x.mean()), prods["EQ"].expected_return, places=4)
                self.assertAlmostEqual(float(x.std()), prods["EQ"].volatility, places=3)

    def test_models_differ_in_shape(self):
        from scenario_models import annual_returns
        _, prods, order, corr = Universe.get()
        k = order.index("EQ")
        kurt = {}
        for m in ("t_copula", "heston", "garch"):
            R, _ = annual_returns(m, prods, order, corr, 1500, 20, seed=4)
            kurt[m] = float(stats.kurtosis(R[:, :, k].ravel()))
        self.assertGreater(max(kurt.values()), 0.5)  # fatter tails than normal (0)

    def test_market_shocks_route_and_keep_inflation(self):
        _, prods, order, corr = Universe.get()
        p = reference(return_distribution="merton")
        sh = market_shocks(p, prods, order, corr, 300, seed=1)
        self.assertEqual(sh.shape[2], len(order) + 1)
        zi = sh[:, :, -1].ravel()
        self.assertAlmostEqual(float(zi.std()), 1.0, places=6)
        r, _ = evaluate(p, prods, Candidate("x", p.current_weights(), Policy(67), is_ci=True), sh, order, corr)
        self.assertGreater(r.success_probability, 0.5)


class CvarAndBlackLittermanTest(unittest.TestCase):
    def test_black_litterman_identities(self):
        from optimizer_cvar import black_litterman
        cov = np.array([[0.04, 0.01], [0.01, 0.02]])
        w = np.array([0.6, 0.4])
        out = black_litterman(cov, w)
        np.testing.assert_allclose(out["pi"], 2.5 * cov @ w)
        out2 = black_litterman(cov, w, P=np.eye(2), q=out["pi"])  # views equal to the prior: unchanged
        np.testing.assert_allclose(out2["mu_bl"], out["pi"], rtol=1e-8)

    def test_milp_respects_caps_policy_and_locks(self):
        from frontier import _prepare
        from optimizer_cvar import linear_policy, mean_cvar_milp
        _, prods, order, corr = Universe.get()
        p = reference()
        from risk import apply_risk_profile
        apply_risk_profile(p)
        z = make_shocks(len(order), 15, 400, seed=5, corr=corr)
        mu = np.array([prods[x].expected_return for x in order])
        sig = np.array([prods[x].volatility for x in order])
        R = mu + sig * z
        f, _, _, _ = _prepare(p, prods, order, corr, None)
        rows, upper = linear_policy(f, len(order))
        out = mean_cvar_milp(p, prods, order, R, policy_rows=rows, upper=upper)
        self.assertTrue(out["success"])
        w = out["weights"]
        self.assertAlmostEqual(sum(w.values()), 1.0, places=6)
        com = sum(v for k, v in w.items() if prods[k].is_commodity)
        self.assertLessEqual(com, p.max_commodity_weight + 1e-3)
        wv = np.array([w.get(k, 0.0) for k in order])
        for A, c0 in rows:  # every house-policy rule holds (up to the switching-cost shrinkage of the total)
            self.assertGreaterEqual(float(A @ wv + c0), -0.01)
        # a holding whose exit cost exceeds any benefit is kept
        prods2 = dict(prods)
        prods2["VA"] = dataclasses.replace(prods["VA"], exit_charge=0.6)
        out2 = mean_cvar_milp(p, prods2, order, R, policy_rows=rows, upper=upper)
        self.assertLess(out2["sold_fraction"]["trad_ira:VA"] if "trad_ira:VA" in out2["sold_fraction"]
                        else next(v for k, v in out2["sold_fraction"].items() if k.endswith(":VA")), 1e-6)


class PersonasTest(unittest.TestCase):
    def test_five_personas_listed(self):
        ls = pz.list_personas()
        ids = {x["id"] for x in ls}
        self.assertIn(pz.DEFAULT_ID, ids)
        self.assertEqual(len(ls), 5)
        self.assertEqual(sum(1 for x in ls if not x["has_proposal"]), 2)  # the reference couple and the TX retiree

    def test_conversion_of_the_earlier_format(self):
        d, extra = pz.load("professional_40_ny_advisory", set())
        self.assertEqual(d["advisory_fee"], 0.01)
        self.assertEqual(d["advisory_fee_current"], 0.0)
        self.assertEqual(d["spending_rule"], "variable_percentage")
        self.assertAlmostEqual(sum(d["proposed_portfolio"].values()), 1.0)
        p = persona_from_dict(d)
        self.assertEqual(p.risk_tolerance, "aggressive")
        d2, extra2 = pz.load("reference_2_3", {"EQ", "BD", "REIT", "NDX"})
        ids = [x["id"] for x in extra2]
        # new products, plus the catalogue products the client holds or is proposed, re-priced with the client's own
        # contract costs (EQ is in the file but neither held nor proposed: the catalogue's stays)
        self.assertEqual(set(ids), {"SPF", "FIXA", "FIXA2", "ALT", "NDX", "BD"})  # REIT costs match: not re-priced
        ndx = next(x for x in extra2 if x["id"] == "NDX")
        self.assertEqual(ndx["expense_ratio"], 0.01)  # the problem statement's 1.00% fund
        from cma import load_universe
        cat = {q["id"]: q for q in load_universe()[0]}
        self.assertEqual(ndx["expected_return"], cat["NDX"]["expected_return"])  # market view stays the consensus

    def test_proposal_is_placed_as_written(self):
        from location import account_targets
        _, prods, order, corr = Universe.get()
        d, _ = pz.load("preretiree_55_fl_annuity", set(prods))
        p = persona_from_dict(d)
        at = account_targets(p.proposed_portfolio, p, prods)
        self.assertEqual(at["trad_ira"], {"EQ": 0.6, "BD": 0.4})
        self.assertEqual(at["trad_401k"], p.account_mix("trad_401k"))  # untouched account stays as it is


class SpendingFeesRiskAversionTest(unittest.TestCase):
    def test_portfolio_based_spending_rules(self):
        from withdrawals import Spending
        p = reference(spending_rule="variable_percentage", vpw_real_rate=0.03, horizon_age=95)
        s = Spending(p, 2)
        b = np.array([1_000_000.0, 500_000.0])
        n = 95 - 65 + 1
        f = 0.03 / (1 - 1.03 ** -n)
        np.testing.assert_allclose(s.this_year(b, age=65, guaranteed=np.array([30_000.0, 30_000.0])),
                                   b * f + 30_000)
        s4 = Spending(reference(spending_rule="four_percent"), 2)
        np.testing.assert_allclose(s4.this_year(b, age=60, guaranteed=0.0), 0.04 * b)
        np.testing.assert_allclose(s4.this_year(b * 0.5, age=61, guaranteed=0.0), 0.04 * b)  # constant real
        sr = Spending(reference(spending_rule="rmd_based"), 1)
        from tax import rmd_factor
        np.testing.assert_allclose(sr.this_year(np.array([1e6]), age=80, guaranteed=0.0), 1e6 / rmd_factor(80))

    def test_separate_fee_for_todays_plan(self):
        from engine import advisory_fee_for
        p = reference(advisory_fee=0.01, advisory_fee_current=0.0)
        ci = Candidate("ci", p.current_weights(), Policy(67), is_ci=True)
        pi = Candidate("pi", p.current_weights(), Policy(67))
        self.assertEqual(advisory_fee_for(p, ci), 0.0)
        self.assertEqual(advisory_fee_for(p, pi), 0.01)
        self.assertEqual(advisory_fee_for(reference(advisory_fee=0.01), ci), 0.01)

    def test_risk_aversion_from_the_profile(self):
        from risk import apply_risk_profile, crra_for
        p = reference()
        apply_risk_profile(p)
        # moderate (level 3): continuous from the questionnaire's average, within level +-0.5 (gamma 2.75 to 3.5)
        g = crra_for(p)
        self.assertTrue(2.75 <= g <= 3.5, g)
        self.assertEqual(crra_for(reference(risk_answers=None, risk_level=3)), 3.0)  # no answers: the level's value
        self.assertEqual(crra_for(reference(risk_answers=None, max_volatility=0.07)), 5.0)
        self.assertEqual(crra_for(reference(crra_gamma=4.0)), 4.0)


class ValidationTest(unittest.TestCase):
    def test_year1_reconciliation_matches(self):
        from validation import reconcile_year1
        _, prods, order, _ = Universe.get()
        for pid in (None, "preretiree_55_fl_annuity", "retiree_62_tx_no_change"):
            with self.subTest(persona=pid):
                d, extra = pz.load(pid, set(prods))
                self.assertEqual(extra, [])
                out = reconcile_year1(persona_from_dict(d), prods, order)
                self.assertTrue(out["all_match"], out)

    def test_sharpe_difference_test_detects_a_fee_gap(self):
        from validation import sharpe_difference_test
        rng = np.random.default_rng(1)
        ci = rng.normal(0.007, 0.03, 240)
        out = sharpe_difference_test(ci - 0.004, ci)  # same returns, 0.4%/month lower
        self.assertLess(out["difference"], 0)
        self.assertTrue(out["significant_at_10pct"])

    def test_crisis_history_is_real(self):
        from validation import _annual_history
        _, prods, order, _ = Universe.get()
        h, missing = _annual_history(prods, order, "2008-01", "2009-12")
        k = order.index("EQ")
        self.assertNotIn("EQ", missing)
        self.assertLess(h[0, k], -0.30)  # US large caps lost about 37% in 2008
        self.assertGreater(h[1, k], 0.20)


class ProvenanceTest(unittest.TestCase):
    def test_sources_report_covers_everything(self):
        from provenance import sources_report
        s = sources_report()
        for k in ("manifest", "official", "assumptions", "cma", "price_history", "decision_register"):
            self.assertIn(k, s)
        self.assertGreaterEqual(len(s["cma"]["firms"]), 10)
        self.assertGreater(len(s["decision_register"]["decisions"]), 40)

    def test_no_api_keys_in_tracked_files(self):
        script = ROOT / "scripts" / "check_secrets.py"
        if not script.exists():
            self.skipTest("scripts/check_secrets.py not present")
        try:
            import dotenv  # noqa: F401
        except ImportError:
            self.skipTest("python-dotenv not installed (requirements-refresh.txt)")
        r = subprocess.run([sys.executable, str(script)], cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
