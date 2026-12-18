"""Pin official static files (tier T1b) by URL + sha256 into data/official/sources.json.

    python scripts/fetch_official.py            # download into data/official/raw/ (gitignored) and pin
    python scripts/fetch_official.py --verify   # re-hash local copies against the pins

Files are public-domain US government publications. A source that refuses automated access (SSA returns
HTTP 403 to scripts) is recorded with status 'unreachable' and its values are marked unverified; we do not
work around a site's access controls.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OFF = ROOT / "data" / "official"
RAW = OFF / "raw"
UA = {"User-Agent": "momo-refresh/1.0 (research; public data)"}

SOURCES = {
    "irs_notice_2026_65": ("https://www.irs.gov/pub/irs-drop/n-26-65.pdf",
                           "IRS Notice 2026-65: segment rates for September 2026 (IRC 417(e) minimum lump sums)"),
    "irs_segment_rates_page": ("https://www.irs.gov/retirement-plans/minimum-present-value-segment-rates",
                               "IRS: minimum present value segment rates (417(e)) history"),
    "irs_rev_proc_2025_32": ("https://www.irs.gov/pub/irs-drop/rp-25-32.pdf",
                             "IRS Rev. Proc. 2025-32: 2026 inflation adjustments (brackets, standard deduction)"),
    "irs_notice_2025_67": ("https://www.irs.gov/pub/irs-drop/n-25-67.pdf",
                           "IRS Notice 2025-67: 2026 retirement plan limits"),
    "irs_pub_590b": ("https://www.irs.gov/publications/p590b",
                     "IRS Publication 590-B: Uniform Lifetime Table (Appendix B)"),
    "irs_notice_2025_40": ("https://www.irs.gov/pub/irs-drop/n-25-40.pdf",
                           "IRS Notice 2025-40: 2026 mortality tables for defined benefit plans"),
    "cms_2026_part_b": ("https://www.cms.gov/newsroom/fact-sheets/2026-medicare-parts-b-premiums-deductibles",
                        "CMS fact sheet: 2026 Medicare Part B premiums and IRMAA tiers"),
    "ssa_pia_formula": ("https://www.ssa.gov/oact/cola/piaformula.html", "SSA: PIA formula bend points"),
    "ssa_auto_adjust": ("https://www.ssa.gov/oact/cola/autoAdj.html", "SSA: automatically adjusted amounts"),
    "ssa_period_life_table": ("https://www.ssa.gov/oact/STATS/table4c6.html", "SSA: period life table"),
}
LICENCE = "US government work, public domain."


def _name(sid: str, url: str) -> str:
    ext = ".pdf" if url.endswith(".pdf") else ".html"
    return sid + ext


def fetch() -> dict:
    import hashlib
    RAW.mkdir(parents=True, exist_ok=True)
    pins = {}
    for sid, (url, title) in SOURCES.items():
        rec = {"id": sid, "url": url, "title": title, "licence_note": LICENCE,
               "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        try:
            r = requests.get(url, headers=UA, timeout=60)
            rec["http_status"] = r.status_code
            if r.status_code == 200:
                f = RAW / _name(sid, url)
                f.write_bytes(r.content)
                rec.update(status="pinned", sha256=hashlib.sha256(r.content).hexdigest(), bytes=len(r.content),
                           local_file=str(f.relative_to(ROOT)).replace("\\", "/"))
            else:
                rec.update(status="unreachable", note=f"HTTP {r.status_code} to automated requests; values that "
                                                      "depend on it are marked unverified")
        except requests.RequestException as e:
            rec.update(status="unreachable", note=type(e).__name__)
        pins[sid] = rec
        print(f"  {rec['status']:11s} {sid}")
    (OFF / "sources.json").write_text(json.dumps(pins, indent=1))
    return pins


def verify() -> int:
    import hashlib
    pins = json.loads((OFF / "sources.json").read_text())
    bad = 0
    for sid, rec in pins.items():
        if rec.get("status") != "pinned":
            continue
        f = ROOT / rec["local_file"]
        if not f.exists():
            print(f"  missing  {sid} (run without --verify to download)")
            continue
        ok = hashlib.sha256(f.read_bytes()).hexdigest() == rec["sha256"]
        bad += not ok
        print(f"  {'ok' if ok else 'CHANGED'}       {sid}")
    return bad


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify", action="store_true")
    a = ap.parse_args()
    sys.exit(verify() if a.verify else (fetch() and 0))
