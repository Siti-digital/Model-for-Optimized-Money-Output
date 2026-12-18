"""Scenario generators (spec 1.6). Each returns a ScenarioSet of NOMINAL ANNUAL GROSS returns
(paths, years, products), before fund expenses (the engine subtracts expense ratios).

All non-normal generators simulate MONTHLY and compound 12 months into a year, then are mean-matched to the
CMA: for every product the cross-path, cross-year mean annual return is shifted to equal the CMA's
arithmetic mean exactly, so models differ in shape (tails, clustering, regimes), not in average (spec 1.6).

  normal     annual normal draws mu + sigma * z (the engine's original behaviour; same seed = same draws)
  bootstrap  block bootstrap of historical monthly product returns (blocks of 3-5 years)
  garch      GARCH(1,1) per product (fitted with `arch` on history; default parameters if unavailable)
  heston     stochastic variance, Euler with full truncation, leverage correlation rho
  regime     2-state Markov regime (calm / stress) fitted by EM on S&P 500 monthly returns (numpy)
  merton     normal diffusion plus Poisson jumps, scaled by each product's equity beta
  t_copula   multivariate Student-t (nu from assumptions) joint shocks: assets crash together

Products with zero volatility (fixed annuities) get their rate every year in every model.
Products with no gated history fall back to normal draws in history-based models (flagged in meta).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

import numpy as np
import pandas as pd

import snapshots as snap
from models import Product

MODELS = ("normal", "bootstrap", "garch", "heston", "regime", "merton", "t_copula")
M = 12


@dataclass
class ScenarioSet:
    name: str
    returns: np.ndarray  # (paths, years, products) nominal annual gross returns
    order: List[str]
    inflation: Optional[np.ndarray] = None  # (paths, years) annual inflation; None = persona.inflation
    meta: Dict = field(default_factory=dict)

    @property
    def shape(self):
        return self.returns.shape


def from_shocks(shocks: np.ndarray, products: Dict[str, Product], order: List[str]) -> ScenarioSet:
    """Adapter: the engine's correlated standard-normal shocks -> gross annual returns (normal model)."""
    mu = np.array([products[p].expected_return for p in order])
    sig = np.array([products[p].volatility for p in order])
    return ScenarioSet("normal", mu + sig * shocks, order, meta={"model": "normal (annual draws)"})


def _chol(corr: np.ndarray) -> np.ndarray:
    w, v = np.linalg.eigh((corr + corr.T) / 2)
    c = v @ np.diag(np.clip(w, 1e-8, None)) @ v.T
    return np.linalg.cholesky(c)


def _annualize(monthly: np.ndarray) -> np.ndarray:
    """(paths, years*12, n) monthly simple returns -> (paths, years, n) compounded annual returns."""
    p, t, n = monthly.shape
    return np.prod(1.0 + monthly.reshape(p, t // M, M, n), axis=2) - 1.0


def mean_match(annual: np.ndarray, mu: np.ndarray) -> np.ndarray:
    return annual + (mu - annual.reshape(-1, annual.shape[2]).mean(axis=0))


def _monthly_params(mu: np.ndarray, sig: np.ndarray):
    """Monthly simple-return mean and std that compound to roughly (mu, sig) annual (exact mean via mean_match)."""
    s2 = np.log(1 + sig ** 2 / (1 + mu) ** 2)  # lognormal annual variance in log space
    m_log = np.log(1 + mu) - s2 / 2
    return np.exp(m_log / M + s2 / (2 * M)) - 1, np.sqrt(s2 / M)


# ------------------------------------------------------------------ history for bootstrap / fits

def product_history(products: Dict[str, Product], order: List[str]) -> pd.DataFrame:
    """Monthly gross total returns per product from gated snapshot proxies (cma_map.json)."""
    import json
    from cma import CMA_MAP, _proxy_for
    cmap = json.loads(CMA_MAP.read_text())["products"]
    accepted = set(snap.gated_tickers()) if snap.available() else set()
    cols = {}
    for p in order:
        w = _proxy_for(p, products[p], cmap, accepted)
        if not w:
            continue
        panel = snap.market_returns(list(w))
        if panel.shape[1] != len(w):
            continue
        cols[p] = sum(panel[t] * wt for t, wt in w.items())
    return pd.DataFrame(cols).sort_index()


# ------------------------------------------------------------------ generators

def gen_normal(mu, sig, corr, n_paths, years, rng, **_):
    z = rng.standard_normal((n_paths, years, len(mu))) @ _chol(corr).T
    return mu + sig * z, {}


def gen_t_copula(mu, sig, corr, n_paths, years, rng, prov=None, **_):
    nu = float(prov.assumption("t_copula_dof")) if prov else 5.0
    mm, ms = _monthly_params(mu, sig)
    z = rng.standard_normal((n_paths, years * M, len(mu))) @ _chol(corr).T
    w = np.sqrt(rng.chisquare(nu, (n_paths, years * M, 1)) / nu)
    t = z / w * np.sqrt((nu - 2) / nu)
    return _annualize(mm + ms * t), {"nu": nu}


def gen_merton(mu, sig, corr, n_paths, years, rng, prov=None, beta=None, **_):
    j = prov.assumption("merton_jump") if prov else {"lambda_per_year": 0.25, "mean": -0.1, "std": 0.08}
    lam, jm, js = j["lambda_per_year"] / M, j["mean"], j["std"]
    beta = np.ones(len(mu)) if beta is None else beta
    mm, ms = _monthly_params(mu, sig)
    jump_var = lam * beta ** 2 * (jm ** 2 + js ** 2)
    ms_d = np.sqrt(np.maximum(ms ** 2 - jump_var, 0.25 * ms ** 2))
    z = rng.standard_normal((n_paths, years * M, len(mu))) @ _chol(corr).T
    nj = rng.poisson(lam, (n_paths, years * M, 1))
    size = nj * jm + np.sqrt(nj) * js * rng.standard_normal((n_paths, years * M, 1))
    r = mm + ms_d * z + beta * size
    return _annualize(np.maximum(r, -0.95)), {"jump": j, "beta": beta.tolist()}


def gen_heston(mu, sig, corr, n_paths, years, rng, prov=None, **_):
    h = prov.assumption("heston") if prov else {"kappa": 3.0, "xi": 0.5, "rho": -0.7}
    kappa, xi, rho = h["kappa"], h["xi"], h["rho"]
    dt = 1.0 / M
    n = len(mu)
    theta = sig ** 2
    v = np.tile(theta, (n_paths, 1))
    L = _chol(corr)
    out = np.empty((n_paths, years * M, n))
    drift = np.log(1 + mu)
    for t in range(years * M):
        z1 = rng.standard_normal((n_paths, n)) @ L.T
        z2 = rho * z1 + np.sqrt(1 - rho ** 2) * rng.standard_normal((n_paths, n))
        vp = np.maximum(v, 0.0)  # full truncation
        out[:, t] = np.exp((drift - 0.5 * vp) * dt + np.sqrt(vp * dt) * z1) - 1
        v = v + kappa * (theta - vp) * dt + xi * np.sqrt(vp * dt) * z2
    return _annualize(out), {"heston": h}


def gen_garch(mu, sig, corr, n_paths, years, rng, prov=None, hist=None, order=None, **_):
    d = prov.assumption("garch_default") if prov else {"alpha": 0.08, "beta": 0.90}
    n = len(mu)
    params = []
    for k in range(n):
        a, b = d["alpha"], d["beta"]
        fitted = False
        if hist is not None and order is not None and order[k] in hist and hist[order[k]].dropna().size >= 120:
            try:
                from arch import arch_model
                res = arch_model(hist[order[k]].dropna() * 100, mean="Constant", vol="GARCH", p=1, q=1,
                                 dist="normal").fit(disp="off")
                a, b = float(res.params["alpha[1]"]), float(res.params["beta[1]"])
                if a + b >= 0.999 or a < 0 or b < 0:
                    a, b = d["alpha"], d["beta"]
                else:
                    fitted = True
            except Exception:  # noqa: BLE001
                pass
        params.append((a, b, fitted))
    mm, ms = _monthly_params(mu, sig)
    uncond = ms ** 2
    alpha = np.array([p[0] for p in params])
    beta = np.array([p[1] for p in params])
    omega = uncond * (1 - alpha - beta)
    L = _chol(corr)
    h = np.tile(uncond, (n_paths, 1))
    eps = np.zeros((n_paths, n))
    out = np.empty((n_paths, years * M, n))
    for t in range(years * M):
        h = omega + alpha * eps ** 2 + beta * h
        eps = np.sqrt(h) * (rng.standard_normal((n_paths, n)) @ L.T)
        out[:, t] = mm + eps
    return _annualize(np.maximum(out, -0.95)), {"garch": {order[k] if order else k: {"alpha": p[0], "beta": p[1],
                                                                                    "fitted": p[2]}
                                                         for k, p in enumerate(params)}}


def fit_hmm2(x: np.ndarray, iters: int = 200, seed: int = 0):
    """Two-state Gaussian HMM by Baum-Welch (numpy). Returns (means, stds, transition, stationary)."""
    rng = np.random.default_rng(seed)
    T = len(x)
    mu = np.array([np.quantile(x, 0.6), np.quantile(x, 0.2)])
    sd = np.array([x.std() * 0.7, x.std() * 1.5])
    A = np.array([[0.95, 0.05], [0.15, 0.85]])
    pi = np.array([0.8, 0.2])
    del rng
    for _ in range(iters):
        b = np.exp(-0.5 * ((x[:, None] - mu) / sd) ** 2) / (sd * np.sqrt(2 * np.pi)) + 1e-300
        al = np.zeros((T, 2)); c = np.zeros(T)
        al[0] = pi * b[0]; c[0] = al[0].sum(); al[0] /= c[0]
        for t in range(1, T):
            al[t] = (al[t - 1] @ A) * b[t]; c[t] = al[t].sum(); al[t] /= c[t]
        be = np.ones((T, 2))
        for t in range(T - 2, -1, -1):
            be[t] = (A @ (b[t + 1] * be[t + 1])) / c[t + 1]
        g = al * be
        g /= g.sum(1, keepdims=True)
        xi = (al[:-1, :, None] * A[None] * (b[1:] * be[1:])[:, None, :]) / c[1:, None, None]
        A = xi.sum(0) / xi.sum(0).sum(1, keepdims=True)
        pi = g[0]
        mu = (g * x[:, None]).sum(0) / g.sum(0)
        sd = np.sqrt((g * (x[:, None] - mu) ** 2).sum(0) / g.sum(0))
    if sd[0] > sd[1]:  # state 0 = calm
        mu, sd, A = mu[::-1], sd[::-1], A[::-1, ::-1]
    w, v = np.linalg.eig(A.T)
    stat = np.real(v[:, np.argmin(np.abs(w - 1))]); stat /= stat.sum()
    return mu, sd, A, stat


def gen_regime(mu, sig, corr, n_paths, years, rng, prov=None, hist_eq=None, beta=None, **_):
    if hist_eq is not None and len(hist_eq) >= 120:
        emu, esd, A, stat = fit_hmm2(hist_eq.values)
        fitted = True
    else:
        emu, esd = np.array([0.01, -0.01]), np.array([0.035, 0.07])
        A, stat, fitted = np.array([[0.97, 0.03], [0.12, 0.88]]), np.array([0.8, 0.2]), False
    # volatility multiplier per state, normalised so the stationary variance multiplier is 1
    mult = esd / np.sqrt(stat @ esd ** 2)
    # mean tilt per state (equity-beta scaled), normalised to zero stationary mean
    tilt = emu - stat @ emu
    beta = np.ones(len(mu)) if beta is None else beta
    mm, ms = _monthly_params(mu, sig)
    L = _chol(corr)
    s = (rng.random(n_paths) < stat[1]).astype(int)
    out = np.empty((n_paths, years * M, len(mu)))
    for t in range(years * M):
        z = rng.standard_normal((n_paths, len(mu))) @ L.T
        out[:, t] = mm + beta * tilt[s][:, None] + ms * mult[s][:, None] * z
        s = np.where(rng.random(n_paths) < A[s, 1], 1, 0)
    return _annualize(np.maximum(out, -0.95)), {"regime": {"fitted": fitted, "monthly_means": emu.tolist(),
                                                           "monthly_stds": esd.tolist(), "transition": A.tolist(),
                                                           "stationary": stat.tolist()}}


def gen_bootstrap(mu, sig, corr, n_paths, years, rng, prov=None, hist=None, order=None, **_):
    blk = prov.assumption("bootstrap_block_months") if prov else [36, 60]
    n = len(mu)
    have = [k for k in range(n) if hist is not None and order[k] in hist]
    panel = hist[[order[k] for k in have]].dropna() if have else pd.DataFrame()
    out = np.empty((n_paths, years * M, n))
    mm, ms = _monthly_params(mu, sig)
    T = len(panel)
    if T >= blk[1]:
        data = panel.values
        for i in range(n_paths):
            idx = []
            while len(idx) < years * M:
                L = int(rng.integers(blk[0], blk[1] + 1))
                st = int(rng.integers(0, T - L + 1))
                idx.extend(range(st, st + L))
            out[i, :, have] = data[idx[: years * M]].T
    missing = [k for k in range(n) if k not in have or T < blk[1]]
    if missing:
        z = rng.standard_normal((n_paths, years * M, n)) @ _chol(corr).T
        for k in missing:
            out[:, :, k] = mm[k] + ms[k] * z[:, :, k]
    return _annualize(out), {"block_months": blk, "history_months": T,
                             "history_window": [str(panel.index[0].date()), str(panel.index[-1].date())] if T else None,
                             "normal_fallback": [order[k] for k in missing]}


GENERATORS: Dict[str, Callable] = {"normal": gen_normal, "bootstrap": gen_bootstrap, "garch": gen_garch,
                                   "heston": gen_heston, "regime": gen_regime, "merton": gen_merton,
                                   "t_copula": gen_t_copula}


def inflation_ar1(n_paths: int, years: int, rng, mean: float, prov=None) -> tuple[np.ndarray, dict]:
    """pi_t = mean + phi (pi_{t-1} - mean) + e, phi and sd from annual BLS CPI-U; mean from T10YIE."""
    cpi = snap.bls_monthly("CUUR0000SA0", prov)
    start = prov.assumption("inflation_ar1_window_start") if prov else "1990-01-31"
    a = cpi[cpi.index >= start].resample("YE").last().pct_change().dropna().values
    phi = float(np.corrcoef(a[:-1], a[1:])[0, 1])
    sd = float(np.std(a[1:] - phi * a[:-1] - (1 - phi) * a.mean(), ddof=1))
    out = np.empty((n_paths, years))
    prev = np.full(n_paths, mean)
    for t in range(years):
        prev = mean + phi * (prev - mean) + sd * rng.standard_normal(n_paths)
        out[:, t] = prev
    return out, {"phi": phi, "sd": sd, "mean": mean, "years_of_data": len(a)}


def generate(model: str, products: Dict[str, Product], order: List[str], corr: np.ndarray, n_paths: int,
             years: int, seed: int = 42, prov: Optional[snap.Provenance] = None, with_inflation: bool = False,
             inflation_mean: Optional[float] = None) -> ScenarioSet:
    if model not in GENERATORS:
        raise ValueError(f"unknown scenario model {model}; choose from {MODELS}")
    prov = prov or snap.Provenance()
    if model == "normal" and not with_inflation:  # identical to the engine's original shocks (same seed)
        from engine import make_shocks
        return from_shocks(make_shocks(len(order), years, n_paths, seed=seed, corr=corr), products, order)
    rng = np.random.default_rng(seed)
    mu = np.array([products[p].expected_return for p in order])
    sig = np.array([products[p].volatility for p in order])
    beta = np.array([products[p].corr_equity * products[p].volatility / max(1e-9, 0.15) for p in order])
    eq = [i for i, p in enumerate(order) if products[p].asset_class == "equity"]
    if eq:
        beta = corr[eq[0]] * sig / max(sig[eq[0]], 1e-9)
    kw = dict(prov=prov, order=order, beta=beta)
    if model in ("bootstrap", "garch"):
        kw["hist"] = product_history(products, order) if snap.available() else None
    if model == "regime" and snap.available():
        kw["hist_eq"] = snap.market_returns(["^SP500TR"], prov).iloc[:, 0].dropna()
    risky = sig > 0
    ann = np.empty((n_paths, years, len(order)))
    meta = {}
    if risky.any():
        idx = np.nonzero(risky)[0]
        sub_corr = corr[np.ix_(idx, idx)]
        kw_sub = {**kw, "order": [order[i] for i in idx], "beta": beta[idx]}
        r, meta = GENERATORS[model](mu[idx], sig[idx], sub_corr, n_paths, years, rng, **kw_sub)
        ann[:, :, idx] = r
    ann[:, :, ~risky] = mu[~risky]
    if model != "normal":
        ann = mean_match(ann, mu)
    infl = None
    if with_inflation:
        infl, imeta = inflation_ar1(n_paths, years, rng, inflation_mean if inflation_mean is not None else 0.025, prov)
        meta["inflation_ar1"] = imeta
    return ScenarioSet(model, ann, list(order), infl, {"model": model, **meta})


def summary(s: ScenarioSet) -> Dict[str, Dict[str, float]]:
    """Per-product annual mean, std, skew, excess kurtosis and worst 1% year (calibration check, spec 6)."""
    from scipy import stats
    out = {}
    for k, p in enumerate(s.order):
        x = s.returns[:, :, k].ravel()
        out[p] = {"mean": float(x.mean()), "std": float(x.std()), "skew": float(stats.skew(x)) if x.std() else 0.0,
                  "excess_kurtosis": float(stats.kurtosis(x)) if x.std() else 0.0, "p01": float(np.quantile(x, 0.01))}
    return out
