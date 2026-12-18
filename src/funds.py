"""Fund maths (spec section 3): share-class cost, tax drag, index quality, switching cost, break-even.

Fee inputs come from SEC DERA fee tables (data/snapshots/fund_fees.csv, T1). A fund that is not in the SEC
data must be given user-supplied fee fields, which are marked is_synthetic.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd
from scipy.optimize import brentq

import snapshots as snap


# ------------------------------------------------------------------ fund profile

@dataclass
class FundProfile:
    ticker: str
    expense_ratio: float
    fee_12b1: float = 0.0
    front_load: float = 0.0
    cdsc_max: float = 0.0
    cdsc_schedule: List[float] = field(default_factory=list)  # CDSC by holding year 1, 2, ...
    redemption_fee: float = 0.0
    turnover: Optional[float] = None
    tax_cost_ratio: Optional[float] = None  # from SEC 10y (else 5y) after-tax-on-distributions returns
    returns: Dict[str, float] = field(default_factory=dict)
    returns_asof: Optional[str] = None
    source: str = ""
    is_synthetic: bool = False


def tax_cost_ratio(pre: float, after_dist: float) -> float:
    """Spec 3.3: 1 - (1 + R_after-tax) / (1 + R_pre-tax)."""
    return float(1 - (1 + after_dist) / (1 + pre))


def default_cdsc_schedule(cdsc_max: float, share_class: str = "") -> List[float]:
    """SEC data give only the maximum CDSC. Shape assumption: C shares 1 year; others decline 1 point a year."""
    if cdsc_max <= 0:
        return []
    if "C" in str(share_class).upper().split():
        return [cdsc_max]
    n = max(1, int(round(cdsc_max * 100)))
    return [cdsc_max * (n - i) / n for i in range(n)]


def fund_profile(ticker: str, overrides: Optional[dict] = None, prov: Optional[snap.Provenance] = None) -> FundProfile:
    """SEC fee table for `ticker`; `overrides` (user-supplied) fill gaps and are flagged is_synthetic."""
    fees = snap.fund_fees()
    row = fees[fees["ticker"] == ticker.upper()] if len(fees) else fees
    overrides = overrides or {}
    if row is None or row.empty:
        need = {"expense_ratio"}
        if not need <= set(overrides):
            raise KeyError(f"{ticker}: not in SEC fee data; supply user fee fields {sorted(need)} (marked is_synthetic)")
        return FundProfile(ticker=ticker.upper(), **{k: v for k, v in overrides.items()
                                                    if k in FundProfile.__dataclass_fields__},
                           source="user-supplied fee fields", is_synthetic=True)
    r = row.iloc[0]
    if prov:
        prov.use(f"SEC_FEES:{ticker.upper()}")
    g = lambda k: float(r[k]) if k in r and pd.notna(r[k]) else 0.0  # noqa: E731
    rets = {k: float(r[k]) for k in r.index if k.startswith("ret_") and pd.notna(r[k])}
    tcr = None
    for h in ("10y", "5y"):
        if f"ret_{h}_before_tax" in rets and f"ret_{h}_after_tax_dist" in rets:
            tcr = tax_cost_ratio(rets[f"ret_{h}_before_tax"], rets[f"ret_{h}_after_tax_dist"])
            break
    cdsc = g("cdsc_max")
    p = FundProfile(ticker=ticker.upper(), expense_ratio=g("expense_ratio"), fee_12b1=g("fee_12b1"),
                    front_load=g("front_load_max"), cdsc_max=cdsc,
                    cdsc_schedule=default_cdsc_schedule(cdsc, r.get("share_class", "")),
                    redemption_fee=g("redemption_fee"),
                    turnover=float(r["turnover"]) if "turnover" in r and pd.notna(r["turnover"]) else None,
                    tax_cost_ratio=tcr, returns=rets, returns_asof=str(r.get("returns_asof", "")) or None,
                    source=f"SEC DERA risk/return summary, accession {r.get('accession')}, filed {r.get('filed')}")
    for k, v in overrides.items():
        setattr(p, k, v)
        p.is_synthetic = True
        p.source += f"; {k} user-supplied"
    return p


# ------------------------------------------------------------------ share-class maths (spec 3.2)

def purchase_price(nav: float, front_load: float) -> float:
    return nav / (1 - front_load)


def redemption_value(nav: float, cdsc_t: float) -> float:
    return nav * (1 - cdsc_t)


def cdsc_at(schedule: Sequence[float], years_held: float) -> float:
    i = int(np.ceil(years_held)) - 1 if years_held > 0 else 0
    return float(schedule[i]) if 0 <= i < len(schedule) else 0.0


def tco(v0: float, horizon: int, r: float, er: float, f12b1: float = 0.0, f_adv: float = 0.0,
        front_load: float = 0.0, cdsc_schedule: Sequence[float] = ()) -> Dict[str, float]:
    """TCO(H) = L V0 + sum_t (ER + 12b-1 + adv) V_t / (1+r)^t + CDSC(H) V_H / (1+r)^H, V_t net of costs."""
    c = er + f12b1 + f_adv
    v = v0 * (1 - front_load)
    load = front_load * v0
    running = 0.0
    for t in range(1, horizon + 1):
        v = v * (1 + r)
        fee = c * v
        v -= fee
        running += fee / (1 + r) ** t
    exit_ = cdsc_at(cdsc_schedule, horizon) * v
    total = load + running + exit_ / (1 + r) ** horizon
    return {"front_load": load, "running_fees_pv": running, "cdsc_pv": exit_ / (1 + r) ** horizon,
            "total_pv": total, "ending_value_net": v - exit_}


def share_class_crossover(v0: float, r: float, a: FundProfile, b: FundProfile, max_years: int = 30) -> Optional[int]:
    """First holding period at which share class `a` becomes cheaper (lower TCO) than `b`."""
    for h in range(1, max_years + 1):
        ta = tco(v0, h, r, a.expense_ratio, a.fee_12b1, 0, a.front_load, a.cdsc_schedule)["total_pv"]
        tb = tco(v0, h, r, b.expense_ratio, b.fee_12b1, 0, b.front_load, b.cdsc_schedule)["total_pv"]
        if ta < tb:
            return h
    return None


def fee_drag(r: float, c: float, years: int) -> float:
    """Spec 1.2: 1 - ((1 + r - c) / (1 + r))^T."""
    return float(1 - ((1 + r - c) / (1 + r)) ** years)


# ------------------------------------------------------------------ index quality (spec 3.4)

def tracking_vs_index(profile: FundProfile, index_ticker: str = "^SP500TR", horizon: str = "10y",
                      prov: Optional[snap.Provenance] = None) -> Optional[Dict[str, float]]:
    """TD = fund annualised return (SEC prospectus, before tax) - index annualised over the same window."""
    key = f"ret_{horizon}_before_tax"
    if key not in profile.returns or not profile.returns_asof:
        return None
    end = pd.Timestamp(str(profile.returns_asof)) + pd.offsets.MonthEnd(0)
    years = int(horizon[:-1])
    idx = snap.market_returns([index_ticker], prov)
    if idx.empty:
        return None
    s = idx.iloc[:, 0]
    s = s[(s.index > end - pd.DateOffset(years=years)) & (s.index <= end)].dropna()
    if len(s) < years * 12 - 1:
        return None
    ann = float((1 + s).prod() ** (12 / len(s)) - 1)
    return {"fund": profile.returns[key], "index": ann, "tracking_difference": profile.returns[key] - ann,
            "expense_ratio": profile.expense_ratio, "window_end": str(end.date()), "index_proxy": index_ticker}


# ------------------------------------------------------------------ switching (spec 3.7)

@dataclass
class Lot:
    value: float
    basis: float
    acquired: date

    def long_term(self, on: date) -> bool:
        return (on - self.acquired).days > 365


@dataclass
class Rates:
    ltcg: float
    st: float  # ordinary rate for short-term gains
    state: float
    state_ltcg: Optional[float] = None
    niit: float = 0.0


def switching_cost(lots: Sequence[Lot], sell_value: float, rates: Rates, sale_date: date, exit_charge: float = 0.0,
                   spread: float = 0.0, new_front_load: float = 0.0, account: str = "taxable",
                   repurchases: Sequence[tuple] = ()) -> Dict[str, object]:
    """C = e V + sum_lots (P - fee - B)(t_cg + t_state) + NIIT + s V / 2 + L_new V (spec 3.7).

    Lots are chosen by specific identification: long-term before short-term, highest basis first.
    Exit charges reduce the amount realised (and so the gain). Inside an IRA/401(k) the tax term is zero.
    `repurchases`: (date, substantially_identical: bool) buys in ANY account incl. IRAs, for the wash-sale flag.
    """
    order = sorted(lots, key=lambda l: (not l.long_term(sale_date), -(l.basis / l.value if l.value else 0)))
    remaining, rows = sell_value, []
    tax = 0.0
    wash = False
    for lot in order:
        if remaining <= 1e-9:
            break
        take = min(remaining, lot.value)
        frac = take / lot.value
        proceeds = take * (1 - exit_charge)
        basis = lot.basis * frac
        gain = proceeds - basis
        lt = lot.long_term(sale_date)
        if account == "taxable":
            st_rate = rates.state_ltcg if (lt and rates.state_ltcg is not None) else rates.state
            fed = rates.ltcg if lt else rates.st
            t = max(gain, 0.0) * (fed + st_rate + rates.niit)
        else:
            t = 0.0
        loss_wash = gain < 0 and any(sub and abs((d - sale_date).days) <= 30 for d, sub in repurchases)
        wash |= loss_wash
        tax += t
        rows.append({"value_sold": take, "basis": basis, "gain": gain, "long_term": lt, "tax": t,
                     "wash_sale_loss_disallowed": loss_wash})
        remaining -= take
    sold = sell_value - max(remaining, 0.0)
    exit_ = exit_charge * sold
    spread_cost = 0.5 * spread * sold
    proceeds_after = sold - exit_ - tax - spread_cost
    load = new_front_load * proceeds_after
    return {"exit_charge": exit_, "tax": tax, "spread": spread_cost, "new_front_load": load,
            "total": exit_ + tax + spread_cost + load, "reinvested": proceeds_after - load,
            "lots": rows, "wash_sale_flag": wash}


def after_tax_liquidation(v0: float, basis: float, r: float, cost: float, years: float, cg_rate: float) -> float:
    """L(T) = V_T - max(V_T - B, 0) * t, with V_T = V0 (1 + r - c)^T."""
    vt = v0 * (1 + r - cost) ** years
    return float(vt - max(vt - basis, 0.0) * cg_rate)


def breakeven_extra_return(v_ci: float, basis_ci: float, cost_ci: float, v_pi: float, basis_pi: float, cost_pi: float,
                           r: float, years: float, cg_rate: float) -> Optional[float]:
    """Find x: L_PI(r + x, T) = L_CI(r, T) (Brent). The annual return edge the PI needs to break even."""
    target = after_tax_liquidation(v_ci, basis_ci, r, cost_ci, years, cg_rate)
    f = lambda x: after_tax_liquidation(v_pi, basis_pi, r + x, cost_pi, years, cg_rate) - target  # noqa: E731
    lo, hi = -0.5, 0.5
    if f(lo) * f(hi) > 0:
        return None
    return float(brentq(f, lo, hi, xtol=1e-10))


def worked_example(years: Sequence[int] = (5, 10, 20), r: float = 0.07) -> Dict[str, object]:
    """Spec 3.7 example: $50k S&P fund, $10k basis, 1% exit, California, then a 1% Nasdaq fund."""
    rates = Rates(ltcg=0.15, st=0.24, state=0.093, niit=0.0)
    sw = switching_cost([Lot(50_000, 10_000, date(2010, 1, 1))], 50_000, rates, date(2026, 11, 25), exit_charge=0.01)
    rate = rates.ltcg + rates.state
    be = {T: breakeven_extra_return(50_000, 10_000, 0.0075, sw["reinvested"], sw["reinvested"], 0.01, r, T, rate)
          for T in years}
    return {"switching_cost": sw["total"], "tax": sw["tax"], "exit": sw["exit_charge"], "reinvested": sw["reinvested"],
            "rates": {"federal_ltcg": rates.ltcg, "state_CA": rates.state, "niit": rates.niit},
            "breakeven_extra_return_by_years": be, "assumed_gross_return": r,
            "ci_expense_ratio": 0.0075, "pi_expense_ratio": 0.01}
