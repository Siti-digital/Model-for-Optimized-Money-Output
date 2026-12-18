"""Map what a client holds (a ticker, a fund name or a catalogue id) to a catalogue product.

Order: the catalogue id itself, the ticker of a product's representative fund, a fund with the same exposure
(EQUIVALENT, e.g. VTI -> SCHB, both the total US market), then suggestions by words in the name. Every mapping says
how it was made, so the advisor sees "VTI is held as SCHB (same exposure)" rather than a silent substitution.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

# ticker -> catalogue id with the same exposure (index or category), for tickers the catalogue does not carry itself
EQUIVALENT = {
    # US total market / large cap
    "VTI": "SCHB", "ITOT": "SCHB", "SPTM": "SCHB", "VTSAX": "SCHB", "FSKAX": "SCHB", "FZROX": "SCHB", "SWTSX": "SCHB",
    "VOO": "EQ", "SPY": "EQ", "SPLG": "EQ", "VFIAX": "EQ", "FXAIX": "EQ", "SWPPX": "EQ", "VV": "EQ", "SCHX": "EQ",
    "IWB": "EQ", "VONE": "EQ",
    "VO": "MID", "IWR": "MID", "SCHM": "MID", "MDY": "MID",
    "VB": "SML", "IWM": "SML", "SCHA": "SML", "VBR": "SML",
    "VUG": "GROW", "IWF": "GROW", "SCHG": "GROW", "QQQM": "NDX",
    "VTV": "VAL", "IWD": "VAL", "SCHV": "VAL",
    "VIG": "DIV", "VYM": "DIV", "DGRO": "DIV", "NOBL": "DIV",
    "VXUS": "XUS", "IXUS": "XUS", "VTIAX": "XUS", "FTIHX": "XUS",
    "VEA": "INTL", "SCHF": "INTL", "EFA": "INTL", "SPDW": "INTL", "VTMGX": "INTL",
    "VWO": "EM", "EEM": "EM", "SCHE": "EM", "SPEM": "EM",
    "ACWI": "WORLD", "VTWAX": "WORLD",
    "USRT": "REIT", "SCHH": "REIT", "IYR": "REIT", "VGSLX": "REIT",
    # bonds
    "SCHZ": "BD", "IUSB": "BD", "SPAB": "BD", "VBTLX": "BND", "FXNAX": "BND",
    "VGSH": "SHORT", "SHY": "SHORT", "SCHO": "SHORT", "VCSH": "SHORT", "ISTB": "SHORT",
    "VGIT": "ITT", "SCHR": "ITT", "IEI": "ITT", "GOVT": "ITT",
    "VGLT": "LTT", "SPTL": "LTT", "EDV": "LTT",
    "TIP": "TIPS", "VTIP": "TIPS", "STIP": "TIPS",
    "VCIT": "IGC", "IGIB": "IGC", "VCLT": "IGC",
    "HYG": "HY", "JNK": "HY", "SPHY": "HY",
    "VTEB": "MUNI", "TFI": "MUNI",
    "BIL": "CASH", "SHV": "CASH", "USFR": "CASH", "VMFXX": "CASH", "SPAXX": "CASH", "SWVXX": "CASH", "FDRXX": "CASH",
    "GLD": "GLD", "GLDM": "GLD", "SGOL": "GLD",
    "VGTSX": "XUS", "AOM": "BAL", "VBIAX": "BAL", "VSMGX": "BAL",
}


def _ticker_of(p: Dict[str, Any]) -> str:
    rf = (p.get("representative_fund") or "").strip()
    t = rf.split(" ")[0] if rf else ""
    return t.upper() if re.fullmatch(r"[A-Za-z.]{1,6}", t) else ""


def _words(s: str) -> set:
    stop = {"fund", "etf", "index", "the", "and", "of", "us", "u.s.", "core", "ishares", "vanguard", "schwab", "trust",
            "admiral", "shares", "class", "inc", "spdr", "-"}
    return {w for w in re.findall(r"[a-z0-9]+", (s or "").lower()) if w not in stop and len(w) > 1}


def resolve(key: str, products: List[Dict[str, Any]], name: str = "") -> Dict[str, Any]:
    """{product_id, how, note} or {product_id: None, suggestions: [...]}."""
    k = (key or "").strip()
    ku = k.upper()
    by_id = {p["id"]: p for p in products}
    if k in by_id:
        return {"product_id": k, "how": "catalogue id"}
    if ku in by_id:
        return {"product_id": ku, "how": "catalogue id"}
    for p in products:
        if ku and _ticker_of(p) == ku:
            return {"product_id": p["id"], "how": f"ticker {ku} is the catalogue's {p['id']}"}
    eq = EQUIVALENT.get(ku)
    if eq and eq in by_id:
        p = by_id[eq]
        return {"product_id": eq, "how": "same exposure",
                "note": f"{ku} is not in the catalogue; held as {eq} ({p.get('representative_fund') or p.get('name')}), "
                        f"which tracks the same market"}
    want = _words(name) | _words(k)
    scored = []
    for p in products:
        s = len(want & (_words(p.get("name", "")) | _words(p.get("representative_fund", ""))))
        if s:
            scored.append((s, p["id"], p.get("name"), p.get("representative_fund")))
    scored.sort(key=lambda x: -x[0])
    return {"product_id": None, "suggestions": [{"id": i, "name": n, "fund": f} for _, i, n, f in scored[:5]]}


def map_holdings(rows: List[Dict[str, Any]], products: List[Dict[str, Any]]) -> Dict[str, Any]:
    """rows: [{ticker_or_id | product_id | ticker, name?, value, account, cost_basis?}] -> mapped rows, notes and
    the rows that could not be mapped (with suggestions)."""
    out, notes, unmapped = [], [], []
    for h in rows:
        key = h.get("ticker_or_id") or h.get("product_id") or h.get("ticker") or ""
        r = resolve(str(key), products, h.get("name") or h.get("source_name") or "")
        if r["product_id"] is None:
            unmapped.append({"holding": key, "name": h.get("name"), "suggestions": r.get("suggestions")})
            continue
        if r.get("note"):
            notes.append(r["note"])
        v = float(h["value"])
        out.append({"product_id": r["product_id"], "value": v, "account": h.get("account") or "taxable",
                    "cost_basis": float(h["cost_basis"]) if h.get("cost_basis") is not None else v})
    return {"holdings": out, "notes": notes, "unmapped": unmapped}
