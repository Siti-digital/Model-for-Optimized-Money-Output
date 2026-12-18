"""Step 1: without a questionnaire or an equity range, the pension playbook's band for the client's age is used."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import personas as pz  # noqa: E402
from models import persona_from_dict  # noqa: E402
from risk import apply_risk_profile  # noqa: E402
from tax import EQUITY_GUIDELINE, guideline  # noqa: E402


class DefaultEquityRangeTest(unittest.TestCase):
    def setUp(self):
        d, _ = pz.load(None, set())  # the reference persona the other tests use
        self.p = persona_from_dict(d)
        self.p.risk_answers = []

    def test_untouched_range_takes_the_playbook_band(self):
        self.p.equity_min, self.p.equity_max = 0.0, 1.0
        prof = apply_risk_profile(self.p)
        lo, hi = guideline(EQUITY_GUIDELINE, self.p.age)
        self.assertEqual((self.p.equity_min, self.p.equity_max), (lo, hi))
        self.assertEqual(tuple(prof.equity_range), (lo, hi))
        self.assertTrue(any("playbook" in r for r in prof.reasons))

    def test_advisor_range_is_kept(self):
        self.p.equity_min, self.p.equity_max = 0.2, 0.5
        prof = apply_risk_profile(self.p)
        self.assertEqual((self.p.equity_min, self.p.equity_max), (0.2, 0.5))
        self.assertFalse(any("playbook" in r for r in prof.reasons))


if __name__ == "__main__":
    unittest.main()
