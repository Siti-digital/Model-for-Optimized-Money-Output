"""Tests for the asset-location mapper (src/location.py).

Run from the repo root:  python3 -m unittest tests.test_location -v
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from cma import load_universe  # noqa: E402
from location import TOLERANCE, locate, tax_profile  # noqa: E402
from models import persona_from_dict  # noqa: E402
from pipeline_trace import products_from_list  # noqa: E402

# A household mix with bonds (inefficient), a REIT (inefficient), broad equity (efficient), a high-growth
# satellite and munis.
MIX = {"EQ": 0.35, "INTL": 0.10, "XLK": 0.05, "BD": 0.25, "MBS": 0.10, "REIT": 0.05, "MUNI": 0.10}


def persona(holdings, **kw):
    d = {"name": "test", "age": 55, "retirement_age": 65, "horizon_age": 95, "annual_spending_real": 60000,
         "inflation": 0.024, "max_volatility": 0.12, "min_success_probability": 0.85,
         "filing_status": "married_joint", "state": "TX", "annual_income": 250000,
         "current_portfolio": holdings}
    d.update(kw)
    return persona_from_dict(d)


def H(pid, value, account, **kw):
    return {"product_id": pid, "value": value, "cost_basis": value, "account": account, **kw}


class LocationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        items, _, _ = load_universe()
        cls.products = products_from_list(items)

    def check_household(self, res, target):
        self.assertTrue(res["within_tolerance"], f"max deviation {res['max_deviation']:.4%}")
        for k, v in target.items():
            self.assertAlmostEqual(res["household"].get(k, 0.0), v / sum(target.values()), delta=TOLERANCE)
        placed = sum(sum(a["holdings"].values()) for a in res["accounts"].values())
        self.assertAlmostEqual(placed, res["movable_total"], delta=1e-6)
        for a in res["accounts"].values():
            self.assertLessEqual(sum(a["holdings"].values()), a["movable"] + 1e-6)

    # (a) all taxable
    def test_all_taxable(self):
        p = persona([H("EQ", 600000, "taxable"), H("BD", 400000, "taxable")])
        res = locate(MIX, p, self.products)
        self.check_household(res, MIX)
        self.assertEqual(set(res["accounts"]["taxable"]["holdings"]), set(MIX))
        for a in ("trad_401k", "trad_ira", "roth"):
            self.assertEqual(res["accounts"][a]["holdings"], {})

    # (b) all IRA
    def test_all_ira(self):
        p = persona([H("EQ", 500000, "trad_ira"), H("BD", 500000, "trad_ira")])
        res = locate(MIX, p, self.products)
        self.check_household(res, MIX)
        self.assertEqual(set(res["accounts"]["trad_ira"]["holdings"]), set(MIX))
        # munis forced into an IRA: the mapper must say the exemption is wasted
        self.assertTrue(any("munis sit in a tax-advantaged account" in n for n in res["notes"]))

    # (c) mixed household
    def test_mixed_household(self):
        p = persona([H("EQ", 300000, "taxable"), H("BD", 250000, "trad_401k"), H("EQ", 150000, "trad_ira"),
                     H("EQ", 100000, "roth")])
        res = locate(MIX, p, self.products)
        self.check_household(res, MIX)
        acc = res["accounts"]
        # munis only in taxable
        self.assertIn("MUNI", acc["taxable"]["holdings"])
        for a in ("trad_401k", "trad_ira", "roth"):
            self.assertNotIn("MUNI", acc[a]["holdings"])
        # the tax-deferred accounts hold the most tax-inefficient assets: all bonds are there
        trad = {}
        for a in ("trad_401k", "trad_ira"):
            for k, x in acc[a]["holdings"].items():
                trad[k] = trad.get(k, 0.0) + x
        self.assertAlmostEqual(trad.get("BD", 0.0) + trad.get("MBS", 0.0), 0.35 * 800000, delta=1)
        self.assertNotIn("BD", acc["taxable"]["holdings"])
        self.assertNotIn("BD", acc["roth"]["holdings"])
        # 401(k) and IRA hold the same mix, split by balance
        w401, wira = acc["trad_401k"]["weights"], acc["trad_ira"]["weights"]
        for k in set(w401) | set(wira):
            self.assertAlmostEqual(w401.get(k, 0.0), wira.get(k, 0.0), places=9)
        # the Roth gets the highest-growth assets that were left
        growth = lambda k: self.products[k].expected_return - self.products[k].expense_ratio  # noqa: E731
        roth = acc["roth"]["holdings"]
        left_for_roth = [k for k in MIX if k not in ("BD", "MBS", "MUNI", "REIT")]
        best = max(left_for_roth, key=growth)
        self.assertIn(best, roth)

    def test_locked_holding_stays(self):
        p = persona([H("SPIA", 100000, "taxable"), H("EQ", 300000, "taxable"), H("BD", 200000, "trad_ira")])
        res = locate({"EQ": 0.6, "BD": 0.4}, p, self.products)
        self.assertEqual(res["accounts"]["taxable"]["locked"], {"SPIA": 100000})
        self.assertAlmostEqual(res["movable_total"], 500000)
        self.check_household(res, {"EQ": 0.6, "BD": 0.4})
        locked_flag = persona([H("EQ", 100000, "roth", locked=True), H("BD", 100000, "roth")])
        res2 = locate({"BD": 1.0}, locked_flag, self.products)
        self.assertEqual(res2["accounts"]["roth"]["locked"], {"EQ": 100000})
        self.assertAlmostEqual(res2["accounts"]["roth"]["holdings"]["BD"], 100000)

    def test_tags(self):
        self.assertEqual(tax_profile(self.products["BD"])["tag"], "inefficient")
        self.assertEqual(tax_profile(self.products["MUNI"])["tag"], "tax_exempt")
        self.assertEqual(tax_profile(self.products["EQ"])["tag"], "efficient")
        self.assertGreater(tax_profile(self.products["BD"])["drag"], tax_profile(self.products["EQ"])["drag"])

    def test_muni_bracket_test_reported(self):
        low = persona([H("EQ", 500000, "taxable")], annual_income=40000)
        high = persona([H("EQ", 500000, "taxable")], annual_income=900000)
        r_low, r_high = locate(MIX, low, self.products), locate(MIX, high, self.products)
        self.assertLess(r_low["muni_test"]["federal_bracket"], r_high["muni_test"]["federal_bracket"])
        self.assertGreaterEqual(r_high["muni_test"]["funds"][0]["tax_equivalent"],
                                r_low["muni_test"]["funds"][0]["tax_equivalent"])

    def test_deterministic(self):
        p = persona([H("EQ", 300000, "taxable"), H("BD", 250000, "trad_401k"), H("EQ", 100000, "roth")])
        self.assertEqual(locate(MIX, p, self.products), locate(MIX, p, self.products))


if __name__ == "__main__":
    unittest.main()
