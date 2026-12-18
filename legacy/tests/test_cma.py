import numpy as np
import pandas as pd
import pytest

import snapshots as snap
from cma import apply_cma, build_cma, ledoit_wolf
from models import load_products
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRODUCTS = load_products(str(ROOT / "data/products.json"))


def test_legacy_mode_is_identity():
    a = apply_cma(PRODUCTS, "legacy")
    assert a.products is PRODUCTS and a.corr is None


def test_simple_cma_uses_no_data_after_cutoff():
    c = build_cma("simple", ["^SP500TR", "AGG"])
    assert c.window[1] <= "2017-12-31"
    for d in c.detail.values():
        assert d["to"] <= "2017-12-31"
    r = snap.market_returns(["^SP500TR"])["^SP500TR"]
    r = r[r.index <= "2017-12-31"].dropna()
    assert c.mean_arith["^SP500TR"] == pytest.approx(r.mean() * 12)


def test_advanced_equity_is_grinold_kroner_sum():
    c = build_cma("advanced", ["^SP500TR"])
    d = c.detail["^SP500TR"]
    assert d["expected_return"] == pytest.approx(d["dividend_yield"] + d["buyback_yield"] + d["real_growth"]
                                                 + d["inflation_T10YIE"] + d["valuation_change"])
    assert c.mean_arith["^SP500TR"] == pytest.approx(d["expected_return"] + 0.5 * c.vol("^SP500TR") ** 2)
    assert 0.02 < d["expected_return"] < 0.12


def test_every_cma_number_traces_to_manifest_or_assumption():
    for mode in ("simple", "advanced"):
        a = apply_cma(PRODUCTS, mode)
        man = snap.manifest()
        assumed = snap.assumptions()
        for sid in a.prov.series:
            assert sid in man
        for aid in a.prov.assumed:
            assert aid in assumed or aid.startswith("product_")
        assert a.prov.series, "CMA consumed no data series"


def test_product_correlation_is_valid_and_vol_assumption_applied():
    a = apply_cma(PRODUCTS, "advanced")
    c = a.corr
    assert np.allclose(c, c.T) and np.allclose(np.diag(c), 1.0)
    assert np.linalg.eigvalsh(c).min() > 0
    assert a.products["OIL"].volatility == pytest.approx(0.35)


def test_ledoit_wolf_shrinks_toward_identity():
    rng = np.random.default_rng(0)
    x = rng.standard_normal((40, 6))
    s, k = ledoit_wolf(x)
    assert 0 <= k <= 1
    sample = np.cov(x - x.mean(0), rowvar=False, bias=True)
    off = ~np.eye(6, dtype=bool)
    assert np.abs(s[off]).sum() <= np.abs(sample[off]).sum() + 1e-12
