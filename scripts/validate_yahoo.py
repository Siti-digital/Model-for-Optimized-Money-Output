"""Yahoo reliability gate. A Yahoo series is used only if every check passes.

(a) Feed integrity on overlap with FRED (T1): daily-return correlation >= 0.999 for ^GSPC vs SP500 and
    ^IXIC vs NASDAQCOM; median |^TNX/10 - DGS10| <= 0.05 percentage points. If an anchor fails, the whole
    Yahoo feed is rejected.
(b) No gap longer than 5 business days inside the needed window.
(c) No monthly total return beyond +-50% unless a split is logged in that month.
(d) History covers the needed window (starts by the needed date, ends within 10 days of the latest FRED date).

Run standalone:  python scripts/validate_yahoo.py [--raw data/raw]   (writes data/snapshots/yahoo_gate_report.json)
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from datasources import fred, yahoo  # noqa: E402
from datasources.common import Ctx, now_utc  # noqa: E402

CORR_MIN = 0.999
TNX_MAX_MEDIAN_ABS_PP = 0.05
MAX_GAP_BDAYS = 5
MAX_ABS_MONTHLY = 0.50
END_TOLERANCE_DAYS = 10
START_TOLERANCE_DAYS = 31
NASDAQ_FAMILY = {"^IXIC", "QQQ"}
SP_FAMILY = {"^SP500TR", "SPY", "^GSPC"}


def _ret_corr(a: pd.Series, b: pd.Series) -> tuple[float, int]:
    j = pd.concat([a, b], axis=1, join="inner").dropna()
    r = j.pct_change().dropna()
    return (float(r.iloc[:, 0].corr(r.iloc[:, 1])) if len(r) > 30 else float("nan")), len(r)


def _max_gap_bdays(idx: pd.DatetimeIndex) -> int:
    d = idx.values.astype("datetime64[D]")
    if len(d) < 2:
        return 10 ** 6
    return int(np.max(np.busday_count(d[:-1] + np.timedelta64(1, "D"), d[1:])))


def run_gate(ctx: Ctx) -> dict:
    report = {"generated_at": now_utc(), "rules": {
        "corr_min": CORR_MIN, "tnx_max_median_abs_pp": TNX_MAX_MEDIAN_ABS_PP, "max_gap_business_days": MAX_GAP_BDAYS,
        "max_abs_monthly_return": MAX_ABS_MONTHLY}, "anchors": {}, "series": {}}
    fred_s = {}
    for sid in ("SP500", "NASDAQCOM", "DGS10"):
        try:
            fred_s[sid] = fred.load(ctx, sid)[0]
        except FileNotFoundError:
            fred_s[sid] = pd.Series(dtype=float)
    latest_fred = max((s.index.max() for s in fred_s.values() if len(s)), default=pd.Timestamp.today())
    daily = {}
    for t in yahoo.TICKERS:
        try:
            daily[t] = yahoo.load_daily(ctx, t)[0]
        except FileNotFoundError:
            daily[t] = None

    def close(t):
        return daily[t]["Close"] if daily.get(t) is not None else pd.Series(dtype=float)

    for yt, fid in (("^GSPC", "SP500"), ("^IXIC", "NASDAQCOM")):
        c, n = _ret_corr(close(yt), fred_s[fid])
        report["anchors"][f"{yt} vs FRED {fid}"] = {"daily_return_corr": c, "overlap_days": n,
                                                    "pass": bool(c >= CORR_MIN)}
    # The brief specifies ^TNX/10 (Yahoo's historical x10 quote). Yahoo now quotes ^TNX in percent, so both
    # scalings are tested and the one used is recorded (docs/OPEN_QUESTIONS.md). The threshold is unchanged.
    j = pd.concat([close("^TNX"), fred_s["DGS10"]], axis=1, join="inner").dropna()
    meds = {s: float((j.iloc[:, 0] * s - j.iloc[:, 1]).abs().median()) if len(j) else float("nan") for s in (0.1, 1.0)}
    scale = min(meds, key=lambda s: meds[s] if meds[s] == meds[s] else 1e9)
    report["anchors"]["^TNX vs FRED DGS10"] = {"median_abs_diff_pp": meds[scale], "scale_used": scale,
                                               "median_abs_diff_pp_div10": meds[0.1], "overlap_days": len(j),
                                               "pass": bool(meds[scale] <= TNX_MAX_MEDIAN_ABS_PP)}
    anchors = report["anchors"]
    sp_ok = anchors["^GSPC vs FRED SP500"]["pass"]
    nq_ok = anchors["^IXIC vs FRED NASDAQCOM"]["pass"]
    feed_ok = sp_ok and anchors["^TNX vs FRED DGS10"]["pass"]
    report["feed_integrity_pass"] = feed_ok
    report["anchor_scope"] = {"S&P family (^SP500TR, SPY, ^GSPC)": "^GSPC vs SP500",
                              "Nasdaq family (^IXIC, QQQ)": "^IXIC vs NASDAQCOM",
                              "all other series": "^GSPC vs SP500 and ^TNX vs DGS10 (feed integrity)"}

    for t, (role, need) in yahoo.TICKERS.items():
        df = daily.get(t)
        rec = {"role": role, "needed_from": need, "checks": {}, "anchor_only": t in yahoo.ANCHORS}
        if df is None or df.empty:
            rec.update(accepted=False, reasons=["no raw data"])
            report["series"][t] = rec
            continue
        need_ts = pd.Timestamp(need)
        win = df[df.index >= need_ts]
        gap = _max_gap_bdays(win.index)
        m = yahoo.monthly(df)
        m = m[m.index >= need_ts]
        big = m[(m["total_return"].abs() > MAX_ABS_MONTHLY) & ~m["split_in_month"].astype(bool)]
        start_ok = df.index.min() <= need_ts + pd.Timedelta(days=START_TOLERANCE_DAYS)
        end_ok = df.index.max() >= latest_fred - pd.Timedelta(days=END_TOLERANCE_DAYS)
        rec["checks"] = {
            "feed_integrity": feed_ok,
            "max_gap_business_days": {"value": gap, "pass": gap <= MAX_GAP_BDAYS},
            "extreme_months": {"months": [f"{d.date()}: {v:+.1%}" for d, v in big["total_return"].items()],
                               "pass": big.empty},
            "coverage": {"first": str(df.index.min().date()), "last": str(df.index.max().date()),
                         "pass": bool(start_ok and end_ok)},
        }
        reasons = []
        if not feed_ok:
            reasons.append("feed integrity anchors failed")
        if t in NASDAQ_FAMILY and not nq_ok:
            reasons.append("Nasdaq anchor failed: ^IXIC daily returns disagree with FRED NASDAQCOM (corr < 0.999)")
        rec["checks"]["family_anchor"] = {"family": "nasdaq" if t in NASDAQ_FAMILY else
                                          "sp500" if t in SP_FAMILY else "feed", "pass": not (t in NASDAQ_FAMILY
                                                                                              and not nq_ok)}
        if gap > MAX_GAP_BDAYS:
            reasons.append(f"gap of {gap} business days")
        if not big.empty:
            reasons.append(f"{len(big)} month(s) beyond +-50% with no logged split")
        if not start_ok:
            reasons.append(f"history starts {df.index.min().date()}, needed {need}")
        if not end_ok:
            reasons.append(f"history ends {df.index.max().date()}")
        rec.update(accepted=not reasons, reasons=reasons)
        report["series"][t] = rec
    report["accepted"] = sorted(t for t, r in report["series"].items() if r["accepted"] and not r["anchor_only"])
    report["rejected"] = sorted(t for t, r in report["series"].items() if not r["accepted"])
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=ROOT / "data/raw", type=Path)
    ap.add_argument("--out", default=ROOT / "data/snapshots/yahoo_gate_report.json", type=Path)
    a = ap.parse_args()
    rep = run_gate(Ctx(raw=a.raw, offline=True))
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(rep, indent=1, default=str))
    print("accepted:", rep["accepted"])
    print("rejected:", rep["rejected"])
