"""Download the raw public datasets the engine needs into data/raw/.

Run from the repo root:   python scripts/download_data.py [--only fred,bls,bea,prices,sec,extras] [--force]

Keys are read from .env (FRED_API_KEY, BLS_API_KEY, BEA_API_KEY, SEC_USER_AGENT) and are never written to disk:
URLs recorded in data/raw/manifest.json have the key stripped. Existing files are skipped unless --force.

Sources (all public, downloadable without login):
  fred/    FRED (St. Louis Fed)      Treasury curve, TIPS, breakevens, credit spreads, corporate HQM curve, CPI, VIX
  bls/     BLS public API v2         CPI-U, CPI-W (Social Security COLA), core CPI, medical CPI
  bea/     BEA NIPA API              PCE price index, real GDP growth
  prices/  Yahoo Finance (yfinance)  daily prices + dividends for ETFs, mutual funds, indices, crypto
  sec/     SEC EDGAR / DERA          fund ticker map + Mutual Fund Prospectus Risk/Return Summary data sets (fee tables)
  extras/  Ken French library, Shiller, Damodaran   factor returns, CAPE, long-run asset class returns
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
MANIFEST = RAW / "manifest.json"

FRED_SERIES = {
    # Treasury nominal curve (daily)
    "DGS3MO": "rates", "DGS1": "rates", "DGS2": "rates", "DGS5": "rates", "DGS10": "rates", "DGS30": "rates",
    "DTB3": "rates", "TB3MS": "rates", "GS10": "rates", "DFF": "rates", "FEDFUNDS": "rates",
    # Real yields and inflation expectations
    "DFII5": "real", "DFII10": "real", "DFII30": "real", "T5YIE": "real", "T10YIE": "real", "T5YIFR": "real",
    # Credit
    "BAMLC0A0CM": "credit", "BAMLC0A0CMEY": "credit", "BAMLH0A0HYM2": "credit", "BAMLH0A0HYM2EY": "credit",
    "AAA": "credit", "BAA": "credit",
    # Corporate high-quality market curve (IRS 417(e) lump-sum discounting)
    "HQMCB2YR": "hqm", "HQMCB5YR": "hqm", "HQMCB10YR": "hqm", "HQMCB20YR": "hqm", "HQMCB30YR": "hqm",
    # Inflation
    "CPIAUCSL": "inflation", "CPILFESL": "inflation", "PCEPI": "inflation",
    # Markets / housing / macro
    "VIXCLS": "markets", "NASDAQCOM": "markets", "SP500": "markets", "MORTGAGE30US": "markets",
    "CSUSHPINSA": "markets", "USREC": "macro", "UNRATE": "macro",
}

BLS_SERIES = {
    "CUUR0000SA0": "CPI-U all items, NSA",
    "CUSR0000SA0": "CPI-U all items, SA",
    "CUUR0000SA0L1E": "CPI-U core (less food & energy), NSA",
    "CWUR0000SA0": "CPI-W all items, NSA (Social Security COLA basis)",
    "CUUR0000SAM": "CPI-U medical care, NSA",
}

BEA_TABLES = [("T20804", "M", "PCE price indexes"), ("T10101", "Q", "Real GDP percent change")]

TICKERS = {
    "equity_us": ["SPY", "VOO", "VTI", "IWM", "QQQ", "ONEQ", "VFIAX", "VFINX", "VTSAX", "FNCMX"],
    "equity_intl": ["EFA", "VEA", "VWO", "VXUS"],
    "active_mf": ["AGTHX", "AIVSX", "FCNTX", "FMAGX", "PRGFX", "VWELX"],
    "balanced": ["VBIAX", "VTINX"],
    "bonds": ["AGG", "BND", "VBMFX", "VBTLX", "SHY", "IEF", "TLT", "TIP", "LQD", "HYG", "MUB", "VWITX"],
    "cash": ["BIL", "SGOV", "VMFXX"],
    "real_estate": ["VNQ", "VGSIX", "IYR"],
    "commodities": ["GLD", "IAU", "DBC", "GSG", "USO", "PDBC"],
    "crypto": ["IBIT", "BTC-USD", "ETH-USD"],
    "indices": ["^GSPC", "^IXIC", "^DJI", "^RUT", "^VIX", "^TNX", "^IRX"],
}

SEC_RR_PAGE = "https://www.sec.gov/data-research/sec-markets-data/mutual-fund-prospectus-riskreturn-summary-data-sets"
SEC_RR_RECENT = 5  # most recent N releases: current fee tables are what the engine needs

EXTRAS = {
    "ff3_factors.zip": "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_CSV.zip",
    "ff5_factors.zip": "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_5_Factors_2x3_CSV.zip",
    "shiller_ie_data.xls": "http://www.econ.yale.edu/~shiller/data/ie_data.xls",
    "damodaran_histretSP.xls": "https://pages.stern.nyu.edu/~adamodar/pc/datasets/histretSP.xls",
    "damodaran_histimpl.xls": "https://pages.stern.nyu.edu/~adamodar/pc/datasets/histimpl.xls",
}


# ---------------------------------------------------------------- helpers

def load_env() -> dict:
    env = {}
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def scrub(url: str) -> str:
    return re.sub(r"(api_key|UserID|registrationkey)=[^&]+", r"\1=<redacted>", url)


class Manifest:
    def __init__(self):
        self.data = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {}

    def add(self, path: Path, source: str, url: str, **extra):
        self.data[str(path.relative_to(RAW)).replace("\\", "/")] = {
            "source": source, "url": scrub(url), "bytes": path.stat().st_size,
            "downloaded_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), **extra}

    def save(self):
        MANIFEST.write_text(json.dumps(self.data, indent=2, sort_keys=True))


def skip(path: Path, force: bool) -> bool:
    if path.exists() and path.stat().st_size > 0 and not force:
        print(f"  skip (exists) {path.relative_to(RAW)}")
        return True
    return False


def log(msg):
    print(msg, flush=True)


# ---------------------------------------------------------------- sources

def fred(env, man, force):
    key = env.get("FRED_API_KEY")
    if not key:
        return log("FRED: no FRED_API_KEY, skipped")
    out = RAW / "fred"
    out.mkdir(parents=True, exist_ok=True)
    meta = {}
    for sid, group in FRED_SERIES.items():
        path = out / f"{sid}.csv"
        if skip(path, force):
            continue
        base = "https://api.stlouisfed.org/fred"
        try:
            info = requests.get(f"{base}/series", params={"series_id": sid, "api_key": key, "file_type": "json"},
                                timeout=30).json()["seriess"][0]
            url = f"{base}/series/observations?series_id={sid}&api_key={key}&file_type=json"
            obs = requests.get(url, timeout=60).json()["observations"]
        except Exception as e:  # noqa: BLE001
            log(f"  FRED {sid} FAILED: {e}")
            continue
        df = pd.DataFrame(obs)[["date", "value"]]
        df["value"] = pd.to_numeric(df["value"], errors="coerce")  # FRED uses "." for missing
        df.to_csv(path, index=False)
        meta[sid] = {k: info.get(k) for k in ("title", "units", "frequency", "seasonal_adjustment",
                                               "observation_start", "observation_end", "last_updated")}
        meta[sid]["group"] = group
        man.add(path, "FRED", url, rows=len(df), title=info.get("title"))
        log(f"  FRED {sid:14s} {len(df):6d} rows  {info.get('title')}")
        time.sleep(0.6)  # FRED allows 120 req/min
    mp = out / "_series_metadata.json"
    old = json.loads(mp.read_text()) if mp.exists() else {}
    mp.write_text(json.dumps({**old, **meta}, indent=2))


def bls(env, man, force):
    out = RAW / "bls"
    out.mkdir(parents=True, exist_ok=True)
    path = out / "bls_cpi.csv"
    if skip(path, force):
        return
    key = env.get("BLS_API_KEY")
    url = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
    rows = []
    this_year = datetime.now().year
    for start in range(1913, this_year + 1, 20):  # API returns at most 20 years per request
        body = {"seriesid": list(BLS_SERIES), "startyear": str(start), "endyear": str(min(start + 19, this_year))}
        if key:
            body["registrationkey"] = key
        r = requests.post(url, json=body, timeout=60).json()
        if r.get("status") != "REQUEST_SUCCEEDED":
            log(f"  BLS {start}: {r.get('status')} {r.get('message')}")
            continue
        for s in r["Results"]["series"]:
            for d in s["data"]:
                rows.append({"series_id": s["seriesID"], "year": int(d["year"]), "period": d["period"],
                             "value": pd.to_numeric(d["value"], errors="coerce")})
        time.sleep(0.5)
    df = pd.DataFrame(rows).sort_values(["series_id", "year", "period"])
    df["series_name"] = df["series_id"].map(BLS_SERIES)
    df.to_csv(path, index=False)
    man.add(path, "BLS", url, rows=len(df), series=list(BLS_SERIES))
    log(f"  BLS {len(df)} rows across {df.series_id.nunique()} series")


def bea(env, man, force):
    key = env.get("BEA_API_KEY")
    if not key:
        return log("BEA: no BEA_API_KEY, skipped")
    out = RAW / "bea"
    out.mkdir(parents=True, exist_ok=True)
    for table, freq, title in BEA_TABLES:
        path = out / f"nipa_{table}_{freq}.csv"
        if skip(path, force):
            continue
        url = (f"https://apps.bea.gov/api/data?UserID={key}&method=GetData&datasetname=NIPA"
               f"&TableName={table}&Frequency={freq}&Year=ALL&ResultFormat=JSON")
        try:
            res = requests.get(url, timeout=120).json()["BEAAPI"]["Results"]
            df = pd.DataFrame(res["Data"])
        except Exception as e:  # noqa: BLE001
            log(f"  BEA {table} FAILED: {e}")
            continue
        df.to_csv(path, index=False)
        man.add(path, "BEA NIPA", url, rows=len(df), title=title)
        log(f"  BEA {table} {len(df)} rows  {title}")


def prices(env, man, force):
    import yfinance as yf
    out = RAW / "prices"
    out.mkdir(parents=True, exist_ok=True)
    for group, tickers in TICKERS.items():
        for t in tickers:
            path = out / f"{t.replace('^', 'IDX_')}.csv"
            if skip(path, force):
                continue
            try:
                tk = yf.Ticker(t)
                df = tk.history(period="max", interval="1d", auto_adjust=False, actions=True)
            except Exception as e:  # noqa: BLE001
                log(f"  prices {t} FAILED: {e}")
                continue
            if df.empty:
                log(f"  prices {t}: no data")
                continue
            df.index = df.index.tz_localize(None) if df.index.tz is not None else df.index
            df.index.name = "date"
            df.to_csv(path)
            man.add(path, "Yahoo Finance via yfinance", f"https://finance.yahoo.com/quote/{t}", rows=len(df),
                    group=group, first=str(df.index[0].date()), last=str(df.index[-1].date()))
            log(f"  prices {t:8s} {len(df):6d} rows  {df.index[0].date()} -> {df.index[-1].date()}")
            time.sleep(0.3)


def sec(env, man, force):
    ua = env.get("SEC_USER_AGENT")
    if not ua:
        return log("SEC: no SEC_USER_AGENT, skipped")
    h = {"User-Agent": ua, "Accept-Encoding": "gzip, deflate"}
    out = RAW / "sec"
    out.mkdir(parents=True, exist_ok=True)

    path = out / "company_tickers_mf.json"
    if not skip(path, force):
        url = "https://www.sec.gov/files/company_tickers_mf.json"
        r = requests.get(url, headers=h, timeout=60)
        r.raise_for_status()
        path.write_bytes(r.content)
        man.add(path, "SEC EDGAR", url)
        log(f"  SEC fund ticker map {len(r.content)/1e6:.1f} MB")

    page = requests.get(SEC_RR_PAGE, headers=h, timeout=60).text
    links = sorted(set(re.findall(r'href="([^"]+_rr1\.zip)"', page)))
    # newest first: names are YYYYqN_rr1 / YYYY-MM_rr1 / YYYY_rr1
    links.sort(key=lambda s: re.search(r"/(\d{4})(?:q(\d)|-(\d\d))?_rr1", s).groups(default="0"), reverse=True)
    for link in links[:SEC_RR_RECENT]:
        url = "https://www.sec.gov" + link if link.startswith("/") else link
        name = url.rsplit("/", 1)[1].replace(".zip", "")
        folder = out / "risk_return" / name
        if folder.exists() and any(folder.iterdir()) and not force:
            log(f"  skip (exists) sec/risk_return/{name}")
            continue
        log(f"  SEC downloading {name} ...")
        r = requests.get(url, headers=h, timeout=600)
        r.raise_for_status()
        folder.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            z.extractall(folder)
        size = sum(f.stat().st_size for f in folder.rglob("*") if f.is_file())
        for f in folder.rglob("*"):
            if f.is_file():
                man.add(f, "SEC DERA Mutual Fund Prospectus Risk/Return Summary", url)
        log(f"  SEC {name}: zip {len(r.content)/1e6:.1f} MB -> extracted {size/1e6:.1f} MB")
        time.sleep(1)


def extras(env, man, force):
    out = RAW / "extras"
    out.mkdir(parents=True, exist_ok=True)
    h = {"User-Agent": env.get("SEC_USER_AGENT") or "momo-research-downloader"}
    for name, url in EXTRAS.items():
        path = out / name
        if skip(path, force):
            continue
        try:
            r = requests.get(url, headers=h, timeout=120)
            r.raise_for_status()
        except Exception as e:  # noqa: BLE001
            log(f"  extras {name} FAILED: {e}")
            continue
        path.write_bytes(r.content)
        man.add(path, url.split("/")[2], url)
        log(f"  extras {name} {len(r.content)/1e6:.2f} MB")


SOURCES = {"fred": fred, "bls": bls, "bea": bea, "prices": prices, "sec": sec, "extras": extras}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=",".join(SOURCES))
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)
    env = load_env()
    man = Manifest()
    for name in a.only.split(","):
        log(f"== {name}")
        try:
            SOURCES[name](env, man, a.force)
        except Exception as e:  # noqa: BLE001
            log(f"{name} FAILED: {e}")
        man.save()
    total = sum(f.stat().st_size for f in RAW.rglob("*") if f.is_file())
    log(f"done. data/raw total {total/1e6:.1f} MB")


if __name__ == "__main__":
    sys.exit(main())
