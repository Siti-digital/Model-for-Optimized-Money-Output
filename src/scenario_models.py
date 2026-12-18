"""Alternative return models for the Monte Carlo (ported from the team's earlier engine, spec 1.6).

persona.return_distribution picks the model. "normal" and "student_t" are drawn directly in engine.make_shocks;
the models here simulate MONTHLY returns, compound each 12 months into a year, then are moment-matched to the
forecasts: every product's annual returns over all paths and years get its forecast (arithmetic) mean and its
forecast volatility exactly, so the models differ in shape (fat tails, volatility clustering, regimes, jumps,
historical crash sequences), not in average or risk level. (The earlier engine matched the mean only; a 2006-2026
bootstrap then carried that window's own, lower volatility and doubled the bad-case wealth.)

  bootstrap  block bootstrap of the products' own monthly history (blocks of 3-5 years keep crash sequences and
             cross-asset timing); products without history fall back to normal draws (listed in meta)
  garch      GARCH(1,1) per product, fitted with `arch` on its monthly history (default parameters otherwise)
  heston     stochastic variance (Euler, full truncation, leverage correlation rho)
  regime     two-state calm / stress Markov regime fitted by EM on US large-cap monthly history
  merton     normal diffusion plus Poisson jumps scaled by each product's equity beta
  t_copula   monthly multivariate Student t: assets crash together

Parameters come from data/assumptions.json (bootstrap_block_months, garch_default, heston, merton_jump,
t_copula_dof) and are recorded in the run's provenance. The engine works on standardised shocks, so the annual
returns R are handed over as z = (R - mu) / sigma; the inflation shock is then drawn conditionally on z so its
J.P. Morgan correlations with the asset classes are kept. Products with zero volatility get their rate every year.
Simulated month by month in one-year chunks, so memory stays at one year of monthly returns.
"""
from __future__ import annotations

from dataclasses import asdict
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

MODELS = ("bootstrap", "garch", "heston", "regime", "merton", "t_copula")
HISTORY_MONTHS = 240  # history-based models use products with 20+ years of monthly history (2008 included)
M = 12


def _assumption(key: str, default):
    try:
        import snapshots as snap
        return snap.assumptions()[key]["value"]
    except Exception:  # noqa: BLE001
        return default


def _chol(corr: np.ndarray) -> np.ndarray:
    w, v = np.linalg.eigh((corr + corr.T) / 2)
    return np.linalg.cholesky(v @ np.diag(np.clip(w, 1e-8, None)) @ v.T)


def _monthly_params(mu: np.ndarray, sig: np.ndarray):
    """Monthly simple-return mean and std that compound to about (mu, sig) a year (the mean is exact after
    mean matching)."""
    s2 = np.log(1 + sig ** 2 / (1 + mu) ** 2)
    m_log = np.log(1 + mu) - s2 / 2
    return np.exp(m_log / M + s2 / (2 * M)) - 1, np.sqrt(s2 / M)


def history(products, order: List[str]) -> Tuple[np.ndarray, List[int], List[str]]:
    """Monthly total-return history (months, k) on the common window of the products that have one (saved
    histories with documented proxies, src/backtest/data.py). Returns (panel, product indices, months)."""
    from backtest.data import common_months, product_returns
    series, have = [], []
    for k, p in enumerate(order):
        d = asdict(products[p])
        if (d.get("volatility") or 0) <= 0:
            continue
        try:
            ret, _ = product_returns(d)
        except Exception:  # noqa: BLE001
            ret = {}
        if len(ret) >= 120:
            series.append(ret)
            have.append(k)
    if not series:
        return np.zeros((0, 0)), [], []
    # products with at least 20 years of history share one window (long enough for 3-5 year blocks and to include
    # 2008); the others are simulated from normal draws
    keep = [i for i in range(len(series)) if len(series[i]) >= HISTORY_MONTHS] or \
        sorted(range(len(series)), key=lambda i: -len(series[i]))[:5]
    series = [series[i] for i in keep]
    have = [have[i] for i in keep]
    months = common_months(series)
    panel = np.array([[s[m] for s in series] for m in months])
    return panel, have, months


def _equity_beta(products, order, corr, sig) -> np.ndarray:
    eq = [i for i, p in enumerate(order) if p == "EQ"] or \
         [i for i, p in enumerate(order) if products[p].asset_class == "equity"]
    if not eq:
        return np.ones(len(order))
    i = eq[0]
    return corr[i] * sig / max(sig[i], 1e-9)


def annual_returns(model: str, products, order: List[str], corr: np.ndarray, n_paths: int, years: int,
                   seed: int = 42, match_volatility: bool = True) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Nominal annual gross returns (paths, years, products) from one of MODELS, matched to the forecasts' mean
    (and volatility unless match_volatility=False)."""
    if model not in MODELS:
        raise ValueError(f"unknown return model {model!r}; choose from {MODELS}")
    rng = np.random.default_rng([seed, 0x5CE])
    mu_all = np.array([products[p].expected_return for p in order])
    sig_all = np.array([products[p].volatility for p in order])
    risky = np.nonzero(sig_all > 0)[0]
    out = np.empty((n_paths, years, len(order)), dtype=np.float32)
    out[:, :, :] = mu_all[None, None, :]
    meta: Dict[str, Any] = {"model": model}
    if len(risky) == 0:
        return out, meta
    mu, sig = mu_all[risky], sig_all[risky]
    C = corr[np.ix_(risky, risky)]
    L = _chol(C)
    n = len(risky)
    mm, ms = _monthly_params(mu, sig)
    beta = _equity_beta(products, order, corr, sig_all)[risky]

    def normal_month():
        return rng.standard_normal((n_paths, n)) @ L.T

    if model == "t_copula":
        nu = float(_assumption("t_copula_dof", 5.0))
        meta["nu"] = nu

        def month(_t):
            z = normal_month()
            w = np.sqrt(rng.chisquare(nu, (n_paths, 1)) / nu)
            return mm + ms * z / w * np.sqrt((nu - 2) / nu)
    elif model == "merton":
        j = _assumption("merton_jump", {"lambda_per_year": 0.25, "mean": -0.1, "std": 0.08})
        lam, jm, js = j["lambda_per_year"] / M, j["mean"], j["std"]
        ms_d = np.sqrt(np.maximum(ms ** 2 - lam * beta ** 2 * (jm ** 2 + js ** 2), 0.25 * ms ** 2))
        meta["jump"] = j

        def month(_t):
            nj = rng.poisson(lam, (n_paths, 1))
            size = nj * jm + np.sqrt(nj) * js * rng.standard_normal((n_paths, 1))
            return np.maximum(mm + ms_d * normal_month() + beta * size, -0.95)
    elif model == "heston":
        h = _assumption("heston", {"kappa": 3.0, "xi": 0.5, "rho": -0.7})
        kappa, xi, rho = h["kappa"], h["xi"], h["rho"]
        theta = np.log(1 + sig ** 2 / (1 + mu) ** 2)
        drift = np.log(1 + mu)
        st = {"v": np.tile(theta, (n_paths, 1))}
        dt = 1.0 / M
        meta["heston"] = h

        def month(_t):
            z1 = normal_month()
            z2 = rho * z1 + np.sqrt(1 - rho ** 2) * rng.standard_normal((n_paths, n))
            vp = np.maximum(st["v"], 0.0)
            r = np.exp((drift - 0.5 * vp) * dt + np.sqrt(vp * dt) * z1) - 1
            st["v"] = st["v"] + kappa * (theta - vp) * dt + xi * np.sqrt(vp * dt) * z2
            return r
    elif model == "garch":
        d = _assumption("garch_default", {"alpha": 0.08, "beta": 0.90})
        panel, have, months = history(products, [order[i] for i in risky])
        a = np.full(n, d["alpha"])
        b = np.full(n, d["beta"])
        fitted = {}
        try:
            from arch import arch_model
            for col, k in enumerate(have):
                x = panel[:, col] * 100
                res = arch_model(x, mean="Constant", vol="GARCH", p=1, q=1, dist="normal").fit(disp="off")
                aa, bb = float(res.params["alpha[1]"]), float(res.params["beta[1]"])
                if aa >= 0 and bb >= 0 and aa + bb < 0.999:
                    a[k], b[k] = aa, bb
                    fitted[order[risky[k]]] = {"alpha": aa, "beta": bb}
        except Exception as e:  # noqa: BLE001  (arch missing or incompatible): default parameters
            meta["note"] = f"arch unavailable ({type(e).__name__}): default GARCH parameters where not fitted"
        uncond = ms ** 2
        omega = uncond * (1 - a - b)
        st = {"h": np.tile(uncond, (n_paths, 1)), "eps": np.zeros((n_paths, n))}
        meta["garch"] = {"default": d, "fitted": fitted, "history_months": len(months)}

        def month(_t):
            st["h"] = omega + a * st["eps"] ** 2 + b * st["h"]
            st["eps"] = np.sqrt(st["h"]) * normal_month()
            return np.maximum(mm + st["eps"], -0.95)
    elif model == "regime":
        from backtest.data import ticker_returns
        eqh = ticker_returns("IVV")
        x = np.array([eqh[m] for m in sorted(eqh)])
        if len(x) >= 120:
            emu, esd, A, stat = fit_hmm2(x)
            fitted = True
        else:
            emu, esd = np.array([0.01, -0.01]), np.array([0.035, 0.07])
            A, stat, fitted = np.array([[0.97, 0.03], [0.12, 0.88]]), np.array([0.8, 0.2]), False
        mult = esd / np.sqrt(stat @ esd ** 2)
        tilt = emu - stat @ emu
        st = {"s": (rng.random(n_paths) < stat[1]).astype(int)}
        meta["regime"] = {"fitted_on": "IVV monthly total returns" if fitted else None, "monthly_means": emu.tolist(),
                          "monthly_stds": esd.tolist(), "transition": A.tolist(), "stationary": stat.tolist()}

        def month(_t):
            s = st["s"]
            r = mm + beta * tilt[s][:, None] + ms * mult[s][:, None] * normal_month()
            st["s"] = np.where(rng.random(n_paths) < A[s, 1], 1, 0)
            return np.maximum(r, -0.95)
    else:  # bootstrap
        blk = _assumption("bootstrap_block_months", [36, 60])
        panel, have, months = history(products, [order[i] for i in risky])
        T = len(panel)
        idx = None
        if T >= blk[1]:
            idx = np.empty((n_paths, years * M), dtype=np.int32)
            for i in range(n_paths):
                seq: List[int] = []
                while len(seq) < years * M:
                    ln = int(rng.integers(blk[0], blk[1] + 1))
                    s0 = int(rng.integers(0, T - ln + 1))
                    seq.extend(range(s0, s0 + ln))
                idx[i] = seq[: years * M]
        have_set = set(have) if idx is not None else set()
        missing = [k for k in range(n) if k not in have_set]
        meta.update(block_months=blk, history_months=T, history_window=[months[0], months[-1]] if T else None,
                    normal_fallback=[order[risky[k]] for k in missing])
        hcols = np.array(have, dtype=int)

        def month(t):
            r = mm + ms * normal_month()
            if idx is not None:
                r[:, hcols] = panel[idx[:, t]]
            return r
        # products without the history are drawn conditionally on the bootstrapped ones (forecast correlations),
        # after the loop below, so their link to stocks and bonds is kept
        cond_missing = (idx is not None and missing and len(hcols) > 0)

    for y in range(years):
        g = np.ones((n_paths, n))
        for m_ in range(M):
            g *= 1.0 + month(y * M + m_)
        out[:, y, risky] = (g - 1.0).astype(np.float32)
    if model == "bootstrap" and cond_missing:
        _conditional_fill(out, risky, hcols, np.array(missing, dtype=int), mu, sig, C, rng)
    # moment match, product by product: the forecasts' mean exactly, and (match_volatility) their volatility, so
    # the models differ only in shape: tails, clustering, regimes, crash sequences
    flat = out[:, :, risky].reshape(-1, n)
    m0, s0 = flat.mean(axis=0), flat.std(axis=0)
    meta["raw_volatility"] = {order[risky[k]]: float(s0[k]) for k in range(n)}
    if match_volatility:
        scale = np.where(s0 > 0, sig / np.maximum(s0, 1e-12), 1.0)
        out[:, :, risky] = (mu + (out[:, :, risky] - m0) * scale).astype(np.float32)
    else:
        out[:, :, risky] += (mu - m0).astype(np.float32)
    meta["matched"] = "mean and volatility" if match_volatility else "mean"
    return out, meta


def _conditional_fill(out, risky, hcols, miss, mu, sig, C, rng) -> None:
    """Replace the missing products' annual returns by draws conditional on the history products' standardised
    annual returns: z_F = C_FH C_HH^-1 z_H + chol(C_FF - C_FH C_HH^-1 C_HF) e."""
    H, F = hcols, miss
    rh = out[:, :, risky[H]].astype(np.float64)
    zh = (rh - rh.reshape(-1, len(H)).mean(0)) / np.maximum(rh.reshape(-1, len(H)).std(0), 1e-12)
    Chh, Cfh, Cff = C[np.ix_(H, H)], C[np.ix_(F, H)], C[np.ix_(F, F)]
    B = np.linalg.solve(Chh + 1e-9 * np.eye(len(H)), Cfh.T).T  # (F, H)
    S = Cff - B @ Cfh.T
    L = _chol(S)
    zf = zh @ B.T + rng.standard_normal(zh.shape[:2] + (len(F),)) @ L.T
    out[:, :, risky[F]] = (mu[F] + sig[F] * zf).astype(np.float32)


def fit_hmm2(x: np.ndarray, iters: int = 200):
    """Two-state Gaussian HMM by Baum-Welch (numpy). Returns (means, stds, transition, stationary); state 0 calm."""
    T = len(x)
    mu = np.array([np.quantile(x, 0.6), np.quantile(x, 0.2)])
    sd = np.array([x.std() * 0.7, x.std() * 1.5])
    A = np.array([[0.95, 0.05], [0.15, 0.85]])
    pi = np.array([0.8, 0.2])
    for _ in range(iters):
        b = np.exp(-0.5 * ((x[:, None] - mu) / sd) ** 2) / (sd * np.sqrt(2 * np.pi)) + 1e-300
        al = np.zeros((T, 2))
        c = np.zeros(T)
        al[0] = pi * b[0]
        c[0] = al[0].sum()
        al[0] /= c[0]
        for t in range(1, T):
            al[t] = (al[t - 1] @ A) * b[t]
            c[t] = al[t].sum()
            al[t] /= c[t]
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
    if sd[0] > sd[1]:
        mu, sd, A = mu[::-1], sd[::-1], A[::-1, ::-1]
    w, v = np.linalg.eig(A.T)
    stat = np.real(v[:, np.argmin(np.abs(w - 1))])
    stat /= stat.sum()
    return mu, sd, A, stat


def to_shocks(R: np.ndarray, products, order: List[str], corr_aug: Optional[np.ndarray], seed: int) -> np.ndarray:
    """Annual returns -> the engine's standardised shocks z = (R - mu) / sigma, plus (corr_aug given) an inflation
    shock drawn conditionally on z: z_inf = c' C^-1 z + sqrt(1 - c' C^-1 c) e."""
    mu = np.array([products[p].expected_return for p in order], dtype=np.float32)
    sig = np.array([products[p].volatility for p in order], dtype=np.float32)
    safe = np.where(sig > 0, sig, 1.0)
    z = np.where(sig > 0, (R - mu) / safe, 0.0).astype(np.float64)
    if corr_aug is None:
        return z
    k = len(order)
    C = corr_aug[:k, :k]
    c = corr_aug[:k, k]
    beta = np.linalg.solve(C + 1e-9 * np.eye(k), c)
    resid = float(max(1.0 - c @ beta, 0.0))
    e = np.random.default_rng([seed, 0x1F1]).standard_normal(z.shape[:2])
    zi = z @ beta + np.sqrt(resid) * e
    zi = zi / max(float(zi.std()), 1e-9)
    return np.concatenate([z, zi[:, :, None]], axis=2)
