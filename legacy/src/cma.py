"""Capital market assumptions (spec 1.4, 1.5).

Two CMAs, both built only from data/snapshots/ plus data/assumptions.json:

- simple   (CI, "what a normal firm uses"): historical arithmetic mean (monthly mean x 12) of each proxy's
           monthly total return, using data up to the CI cut-off (2017-12-31) only.
- advanced (PI, forward-looking):
    equity   Grinold-Kroner: D/P (trailing Yahoo dividends / price) + buyback yield (assumption)
             + real earnings growth (BEA real GDP per capita, trailing average) + T10YIE inflation
             + valuation change (0 unless ENABLE_ACADEMIC=1)
    bonds    starting yield (DGS10 / DGS30) - expected default loss (corporate OAS x LGD x corporate share)
    gold     T10YIE + real return assumption
    REIT     Gordon: VNQ dividend yield + BLS rent-of-primary-residence growth (10-year CAGR)
    commod.  3-month T-bill + roll return assumption
    crypto   scenario range only (no point forecast); simulated at the T-bill rate, both ends reported.
  Model outputs are compound (geometric) expectations; the engine draws arithmetic annual returns, so
  mu_arith = g + sigma^2 / 2 (spec 1.1, volatility drag).

Risk (both modes): annualised Ledoit-Wolf covariance of monthly total returns (spec 1.5). Simple mode uses
<= cut-off data, advanced mode the full history. Product mean/covariance = proxy-weight blends.

cma_mode="legacy" (default) leaves products untouched, so default runs reproduce the golden baseline.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

import snapshots as snap
from models import Product

ROOT = Path(__file__).resolve().parent.parent
CMA_MAP = ROOT / "data" / "cma_map.json"
MODES = ("legacy", "simple", "advanced")
MONTHS = 12
MIN_PANEL_MONTHS = 60


def ledoit_wolf(x: np.ndarray) -> Tuple[np.ndarray, float]:
    """Ledoit-Wolf (2004) shrinkage of the sample covariance toward a scaled identity. x: (T, n), complete rows."""
    t, n = x.shape
    x = x - x.mean(axis=0)
    s = x.T @ x / t
    mu = np.trace(s) / n
    delta = np.sum((s - mu * np.eye(n)) ** 2) / n
    beta = sum(np.sum((np.outer(r, r) - s) ** 2) for r in x) / (n * t * t)
    shrink = 0.0 if delta == 0 else min(beta, delta) / delta
    return shrink * mu * np.eye(n) + (1 - shrink) * s, float(shrink)


def nearest_pd_corr(c: np.ndarray) -> np.ndarray:
    w, v = np.linalg.eigh((c + c.T) / 2)
    c = v @ np.diag(np.clip(w, 1e-6, None)) @ v.T
    d = np.sqrt(np.diag(c))
    return c / np.outer(d, d)


def shrunk_covariance(panel: pd.DataFrame) -> Tuple[np.ndarray, dict]:
    """Annualised covariance. Vols from each series' own history; correlations Ledoit-Wolf shrunk.

    With >= 60 complete months, LW runs on the standardised complete panel. Otherwise (a short series such
    as bitcoin), correlations are pairwise-complete and shrunk with the LW intensity estimated on the
    longest complete sub-panel; the result is projected to the nearest valid correlation matrix.
    """
    vol = panel.std(ddof=1).fillna(0.0).values * np.sqrt(MONTHS)
    flat = vol < 1e-12  # constant series (e.g. a fixed annuity credited monthly): no risk, no correlation
    if flat.any():
        n = panel.shape[1]
        cov = np.zeros((n, n))
        info = {"constant_series": [c for c, f in zip(panel.columns, flat) if f]}
        if (~flat).sum() > 0:
            sub, sub_info = shrunk_covariance(panel.loc[:, ~flat])
            idx = np.nonzero(~flat)[0]
            cov[np.ix_(idx, idx)] = sub
            info.update(sub_info)
        return cov, info
    complete = panel.dropna()
    info = {"complete_months": len(complete), "method": "ledoit_wolf_correlation"}
    if len(complete) >= MIN_PANEL_MONTHS:
        z = (complete - complete.mean()) / complete.std(ddof=1)
        c, shrink = ledoit_wolf(z.values)
        d = np.sqrt(np.diag(c))
        corr = c / np.outer(d, d)
    else:
        corr = panel.corr(min_periods=24).fillna(0.0).values
        longest = panel.drop(columns=panel.count().idxmin()).dropna() if panel.shape[1] > 1 else complete
        shrink = ledoit_wolf(((longest - longest.mean()) / longest.std(ddof=1)).values)[1] if len(longest) > 24 else 0.5
        corr = (1 - shrink) * corr + shrink * np.eye(len(corr))
        info["method"] = "pairwise_correlation_shrunk"
    info["shrinkage"] = shrink
    corr = nearest_pd_corr(corr)
    return np.outer(vol, vol) * corr, info


@dataclass
class CMA:
    mode: str
    assets: List[str]
    mean_geometric: Dict[str, float]  # advanced: model output; simple: historical CAGR
    mean_arith: Dict[str, float]  # what the simulator draws (nominal, annual)
    cov: np.ndarray  # annualised, asset order
    window: Tuple[str, str]
    detail: Dict[str, dict] = field(default_factory=dict)
    ranges: Dict[str, Tuple[float, float]] = field(default_factory=dict)
    cov_info: dict = field(default_factory=dict)
    prov: snap.Provenance = field(default_factory=snap.Provenance)

    def vol(self, a: str) -> float:
        i = self.assets.index(a)
        return float(np.sqrt(self.cov[i, i]))


def _last(s: pd.Series, asof: Optional[pd.Timestamp]) -> Tuple[float, str]:
    s = s.dropna()
    if asof is not None:
        s = s[s.index <= asof]
    return float(s.iloc[-1]), str(s.index[-1].date())


def _advanced_asset(a: str, spec: dict, prov: snap.Provenance, asof=None) -> Tuple[float, dict]:
    m = spec["model"]
    infl, infl_d = _last(snap.fred_monthly("T10YIE", prov), asof)
    infl /= 100
    if m == "grinold_kroner":
        dy_s = snap.market_returns([spec["dividend_ticker"]], prov, column="dividend_yield_ttm")
        dy, dy_d = _last(dy_s.iloc[:, 0], asof)
        gdp = snap.bea_series("BEA_REAL_GDP_PC", prov)
        if asof is not None:
            gdp = gdp[gdp.index <= asof]
        n = int(prov.assumption("real_growth_window_years"))
        g = float((gdp.iloc[-1] / gdp.iloc[-1 - n]) ** (1 / n) - 1)
        bb = prov.assumption("buyback_yield")
        dpe = prov.assumption("valuation_change")
        if os.environ.get("ENABLE_ACADEMIC") == "1":
            dpe = _cape_valuation_change(prov)
        er = dy + bb + g + infl + dpe
        return er, {"model": "Grinold-Kroner", "dividend_yield": dy, "dividend_asof": dy_d, "buyback_yield": bb,
                    "real_growth": g, "inflation_T10YIE": infl, "valuation_change": dpe, "expected_return": er}
    if m == "bond_yield":
        y, y_d = _last(snap.fred_monthly(spec["yield_series"], prov), asof)
        y /= 100
        edl = 0.0
        if spec.get("credit"):
            oas, _ = _last(snap.fred_monthly("BAMLC0A0CM", prov), asof)
            edl = oas / 100 * prov.assumption("loss_given_default") * prov.assumption("aggregate_corporate_share")
        return y - edl, {"model": "starting yield - expected default loss", "yield": y, "yield_asof": y_d,
                         "expected_default_loss": edl, "expected_return": y - edl}
    if m == "gold":
        r = infl + prov.assumption("gold_real_return")
        return r, {"model": "inflation + real return", "inflation_T10YIE": infl, "expected_return": r}
    if m == "gordon_reit":
        dy_s = snap.market_returns([spec["dividend_ticker"]], prov, column="dividend_yield_ttm")
        dy, dy_d = _last(dy_s.iloc[:, 0], asof)
        rent = snap.bls_monthly("CUUR0000SEHA", prov)
        if asof is not None:
            rent = rent[rent.index <= asof]
        g = float((rent.iloc[-1] / rent.iloc[-121]) ** (1 / 10) - 1)
        return dy + g, {"model": "Gordon growth", "dividend_yield": dy, "dividend_asof": dy_d,
                        "rent_growth_10y": g, "expected_return": dy + g}
    if m == "commodity":
        tb, tb_d = _last(snap.fred_monthly("DGS3MO", prov), asof)
        roll = prov.assumption("commodity_roll_return")
        return tb / 100 + roll, {"model": "T-bill collateral + roll", "tbill": tb / 100, "roll": roll,
                                  "expected_return": tb / 100 + roll}
    if m == "crypto_range":
        tb, _ = _last(snap.fred_monthly("DGS3MO", prov), asof)
        lo, hi = prov.assumption("crypto_scenario_low"), prov.assumption("crypto_scenario_high")
        return tb / 100, {"model": "scenario range only (no point forecast)", "simulated_at_tbill": tb / 100,
                          "range": [lo, hi], "expected_return": None}
    raise ValueError(f"unknown asset model {m}")


def _cape_valuation_change(prov: snap.Provenance) -> float:
    """ENABLE_ACADEMIC=1 only: mean reversion of CAPE toward its long-run median over 10 years (Shiller)."""
    p = ROOT / "data" / "processed" / "shiller_monthly.csv"
    df = pd.read_csv(p).dropna(subset=["cape"])
    prov.assumed["academic_shiller_cape"] = {"id": "academic_shiller_cape", "value": "Shiller CAPE (academic)",
                                             "rationale": "ENABLE_ACADEMIC=1: CAPE mean reversion, labelled academic."}
    now, med = df["cape"].iloc[-1], df["cape"].median()
    return float((med / now) ** (1 / 10) - 1)


def build_cma(mode: str, assets: List[str], cutoff: Optional[str] = None) -> CMA:
    if mode not in ("simple", "advanced"):
        raise ValueError(f"cma_mode must be one of {MODES}")
    prov = snap.Provenance()
    cut = pd.Timestamp(cutoff or prov.assumption("ci_cutoff"))
    panel = snap.market_returns(assets, prov)
    missing = [a for a in assets if a not in panel]
    if missing:
        raise KeyError(f"no gated snapshot series for {missing}")
    window_panel = panel[panel.index <= cut] if mode == "simple" else panel
    cov, info = shrunk_covariance(window_panel)
    vols = np.sqrt(np.diag(cov))
    mg, ma, detail, ranges = {}, {}, {}, {}
    amodels = json.loads(CMA_MAP.read_text())["asset_models"]
    for i, a in enumerate(assets):
        if mode == "simple":
            r = window_panel[a].dropna()
            arith = float(r.mean() * MONTHS)
            geo = float((1 + r).prod() ** (MONTHS / len(r)) - 1)
            detail[a] = {"model": "historical mean", "months": len(r), "from": str(r.index[0].date()),
                         "to": str(r.index[-1].date()), "arith_mean": arith, "cagr": geo,
                         "std_error": float(r.std(ddof=1) * np.sqrt(MONTHS) / np.sqrt(len(r) / MONTHS))}
            mg[a], ma[a] = geo, arith
        else:
            er, d = _advanced_asset(a, amodels[a], prov)
            mg[a] = er
            ma[a] = er + 0.5 * vols[i] ** 2
            d["arith_for_simulation"] = ma[a]
            detail[a] = d
            if "range" in d:
                ranges[a] = tuple(d["range"])
    win = (str(window_panel.dropna(how="all").index[0].date()), str(window_panel.index[-1].date()))
    return CMA(mode, assets, mg, ma, cov, win, detail, ranges, info, prov)


def _proxy_for(pid: str, product: Product, cmap: dict, accepted: set) -> Optional[Dict[str, float]]:
    spec = cmap.get(pid)
    if spec is None or spec.get("fixed"):
        return None
    for key in ("proxy", "fallback_proxy"):
        w = spec.get(key)
        if w and all(t in accepted for t in w):
            return w
    return None


@dataclass
class AppliedCMA:
    products: Dict[str, Product]
    corr: Optional[np.ndarray]  # full product correlation, or None (legacy)
    cma: Optional[CMA]
    table: List[dict]
    synthetic_products: List[str]
    prov: snap.Provenance


def apply_cma(products: Dict[str, Product], mode: str = "legacy") -> AppliedCMA:
    """Return products with expected_return / volatility from the CMA, plus a full correlation matrix."""
    if mode == "legacy":
        return AppliedCMA(products, None, None, [], [], snap.Provenance())
    if mode not in MODES:
        raise ValueError(f"cma_mode must be one of {MODES}")
    cmap = json.loads(CMA_MAP.read_text())["products"]
    accepted = set(snap.gated_tickers())
    order = list(products)
    proxies = {p: _proxy_for(p, products[p], cmap, accepted) for p in order}
    assets = sorted({t for w in proxies.values() if w for t in w})
    cma = build_cma(mode, assets) if assets else None
    prov = cma.prov if cma else snap.Provenance()
    n = len(order)
    W = np.zeros((n, len(assets)))
    for i, p in enumerate(order):
        for t, w in (proxies[p] or {}).items():
            W[i, assets.index(t)] = w
    cov = W @ cma.cov @ W.T if cma else np.zeros((n, n))
    new, table, synthetic = {}, [], []
    for i, p in enumerate(order):
        prod, spec = products[p], cmap.get(p, {})
        if proxies[p] is not None:
            mu = float(sum(w * cma.mean_arith[t] for t, w in proxies[p].items()))
            vol = float(np.sqrt(cov[i, i]))
            if spec.get("vol_assumption"):  # keep the proxy's correlations, replace its volatility
                vol = float(prov.assumption(spec["vol_assumption"]))
                s = vol / max(np.sqrt(cov[i, i]), 1e-12)
                cov[i, :] *= s
                cov[:, i] *= s
            src = (f"CMA {mode}: proxy {proxies[p]}, mean {mu:.2%} (arith, nominal), vol {vol:.1%} "
                   f"[{cma.window[0]} to {cma.window[1]}]")
            new[p] = replace(prod, expected_return=mu, volatility=vol, source=src)
            table.append({"product_id": p, "proxy": proxies[p], "expected_return": mu, "volatility": vol,
                          "is_synthetic": False, "detail": {t: cma.detail[t] for t in proxies[p]}})
        elif spec.get("fixed"):
            vol = float(prov.assumption(spec.get("vol_assumption", "fixed_annuity_volatility")))
            new[p] = replace(prod, volatility=vol, source=f"Fixed contract rate {prod.expected_return:.2%} (persona input)")
            table.append({"product_id": p, "proxy": None, "expected_return": prod.expected_return, "volatility": vol,
                          "is_synthetic": False, "detail": {"model": "contract rate (persona input)"}})
        else:
            new[p] = replace(prod, source=f"{prod.source} [is_synthetic: no gated proxy; products.json values kept]")
            synthetic.append(p)
            prov.assumed[f"product_{p}_legacy"] = {"id": f"product_{p}_legacy", "value": {
                "expected_return": prod.expected_return, "volatility": prod.volatility},
                "rationale": f"{p} has no gated market proxy; products.json placeholder kept."}
            table.append({"product_id": p, "proxy": None, "expected_return": prod.expected_return,
                          "volatility": prod.volatility, "is_synthetic": True, "detail": {}})
    vols = np.array([new[p].volatility for p in order])
    corr = np.eye(n)
    for i in range(n):
        for j in range(n):
            if i != j and proxies[order[i]] and proxies[order[j]] and cov[i, i] > 0 and cov[j, j] > 0:
                corr[i, j] = cov[i, j] / np.sqrt(cov[i, i] * cov[j, j])
    for i, p in enumerate(order):  # legacy products keep their one-factor equity correlation to proxied products
        if proxies[p] is None and not cmap.get(p, {}).get("fixed"):
            for j, q in enumerate(order):
                if i != j:
                    corr[i, j] = corr[j, i] = products[p].corr_equity * (products[q].corr_equity if proxies[q] is None else 1.0)
    corr = nearest_pd_corr(corr)
    del vols
    return AppliedCMA(new, corr, cma, table, synthetic, prov)
