from datetime import date

import pytest

import funds
from funds import FundProfile, Lot, Rates


def test_worked_example_from_spec_reproduces_10099_in_california():
    w = funds.worked_example(years=(5, 10, 20))
    assert w["switching_cost"] == pytest.approx(10_098.5)  # spec 3.7 quotes $10,099
    assert w["exit"] == pytest.approx(500.0)
    be = w["breakeven_extra_return_by_years"]
    assert be[5] > be[10] > be[20] > 0  # longer horizon -> smaller annual edge needed
    assert 0.010 < be[20] and be[5] < 0.026  # within the doc's 1.2-2.6% band edges


def test_breakeven_root_is_exact():
    x = funds.breakeven_extra_return(50_000, 10_000, 0.0075, 39_901.5, 39_901.5, 0.01, 0.07, 10, 0.243)
    lci = funds.after_tax_liquidation(50_000, 10_000, 0.07, 0.0075, 10, 0.243)
    lpi = funds.after_tax_liquidation(39_901.5, 39_901.5, 0.07 + x, 0.01, 10, 0.243)
    assert lpi == pytest.approx(lci, abs=1e-4)


def test_lot_selection_long_term_first_highest_basis_first_and_ira_untaxed():
    lots = [Lot(10_000, 9_000, date(2026, 6, 1)),  # short-term
            Lot(10_000, 4_000, date(2015, 1, 1)),
            Lot(10_000, 8_000, date(2016, 1, 1))]
    r = Rates(ltcg=0.15, st=0.32, state=0.05)
    out = funds.switching_cost(lots, 10_000, r, date(2026, 11, 25))
    assert out["lots"][0]["basis"] == pytest.approx(8_000)  # long-term, highest basis
    assert out["tax"] == pytest.approx(2_000 * 0.20)
    ira = funds.switching_cost(lots, 30_000, r, date(2026, 11, 25), account="trad_ira")
    assert ira["tax"] == 0.0


def test_wash_sale_flag():
    lots = [Lot(10_000, 12_000, date(2020, 1, 1))]
    r = Rates(ltcg=0.15, st=0.32, state=0.0)
    flagged = funds.switching_cost(lots, 10_000, r, date(2026, 11, 25), repurchases=[(date(2026, 12, 10), True)])
    clean = funds.switching_cost(lots, 10_000, r, date(2026, 11, 25), repurchases=[(date(2027, 2, 1), True)])
    assert flagged["wash_sale_flag"] and not clean["wash_sale_flag"]


def test_share_class_tco_a_vs_c_crossover_about_six_years():
    # spec 3.2: A share 5.75% load / 0.60% ER vs C share no load / 1.60% ER (incl. 1% 12b-1): A wins after ~6y
    a = FundProfile("A", expense_ratio=0.0060, front_load=0.0575)
    c = FundProfile("C", expense_ratio=0.0060, fee_12b1=0.0100, cdsc_schedule=[0.01])
    h = funds.share_class_crossover(100_000, 0.06, a, c)
    assert 5 <= h <= 7


def test_tax_cost_ratio_and_fee_drag():
    assert funds.tax_cost_ratio(0.10, 0.09) == pytest.approx(1 - 1.09 / 1.10)
    assert funds.fee_drag(0.055, 0.01, 20) == pytest.approx(0.17, abs=0.01)  # spec 1.2: about 17%


def test_sec_profile_and_index_tracking():
    v = funds.fund_profile("VFIAX")
    assert not v.is_synthetic and 0 < v.expense_ratio < 0.002
    td = funds.tracking_vs_index(v)
    assert td is not None and abs(td["tracking_difference"]) < 0.005


def test_unknown_fund_requires_user_fields_and_is_synthetic():
    with pytest.raises(KeyError):
        funds.fund_profile("ZZZZX")
    p = funds.fund_profile("ZZZZX", overrides={"expense_ratio": 0.01})
    assert p.is_synthetic and p.expense_ratio == 0.01
