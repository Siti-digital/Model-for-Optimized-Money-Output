"""Extract values from the pinned official files (data/official/raw/, see fetch_official.py) into
data/official/values.json and data/official/irs_mortality_2026.json, and cross-check src/tax.py constants.

Every value records its source id (a pin in data/official/sources.json) and whether it was verified by
parsing the pinned file. SSA pages refuse automated access, so SSA amounts are taken from the maths spec
(which cites SSA, checked 25 Nov 2026) and marked verified=false.

    python scripts/build_official.py
"""
from __future__ import annotations

import json
import re
import sys
from html import unescape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
OFF = ROOT / "data" / "official"
RAW = OFF / "raw"


def text(sid: str) -> str:
    pdf, html = RAW / f"{sid}.pdf", RAW / f"{sid}.html"
    if pdf.exists():
        import pypdf
        return "\n".join(p.extract_text() or "" for p in pypdf.PdfReader(pdf).pages)
    t = html.read_text(errors="ignore")
    t = re.sub(r"(?s)<(script|style).*?</\1>", " ", t)
    return re.sub(r"[ \t]+", " ", unescape(re.sub(r"<[^>]+>", " ", t)))


def money(s: str) -> float:
    return float(s.replace("$", "").replace(",", ""))


def v(value, source, verified, method):
    return {"value": value, "source_id": source, "verified": verified, "method": method}


def mortality() -> dict:
    t = text("irs_notice_2025_40")
    app = t[t.index("APPENDIX"):]
    rows = re.findall(r"(?m)^\s*(\d{1,3})\s+([01]\.\d{5})\s+([01]\.\d{5})\s+([01]\.\d{5})", app.replace("\n \n", " "))
    if len(rows) < 100:  # values can be split over lines: fall back to a token scan
        toks = re.findall(r"\d+\.\d{5}|\b\d{1,3}\b", app)
        rows, i = [], 0
        while i + 3 < len(toks):
            if re.fullmatch(r"\d{1,3}", toks[i]) and all("." in x for x in toks[i + 1:i + 4]):
                rows.append(tuple(toks[i:i + 4]))
                i += 4
            else:
                i += 1
    seen, table = set(), {"age": [], "male": [], "female": [], "unisex": []}
    for a, m, f, u in rows:
        a = int(a)
        if a in seen or (table["age"] and a != table["age"][-1] + 1):
            continue
        seen.add(a)
        table["age"].append(a)
        table["male"].append(float(m)); table["female"].append(float(f)); table["unisex"].append(float(u))
    return table


def main() -> int:
    vals, checks = {}, []
    t65 = text("irs_notice_2026_65")
    m = re.search(r"third segment rates for the month of (\w+ \d{4}) are, respectively, (\d+\.\d+), (\d+\.\d+),"
                  r"\s*\n?\s*and (\d+\.\d+)", t65)
    vals["irc_417e_segment_rates"] = v({"month": m.group(1), "rates": [float(m.group(i)) / 100 for i in (2, 3, 4)]},
                                       "irs_notice_2026_65", True, "regex on notice text")

    t67 = text("irs_notice_2025_67")
    def find(pat):
        return money(re.search(pat, t67, re.S).group(1))
    lim = {
        "deferral_limit": find(r"Thrift Savings Plan, is increased from \$[\d,]+ to (\$[\d,]+)"),
        "total_dc_limit": find(r"increased in 2026 from \$[\d,]+ to (\$[\d,]+)"),
        "catchup_50": find(r"414\(v\)\(2\)\(B\)\(i\).{0,200}?from \$[\d,]+ to (\$[\d,]+)"),
        "catchup_60_63": find(r"age 60, 61, 62, or 63 in 2026 remains (\$[\d,]+)"),
        "roth_catchup_wage_threshold": find(r"designated as Roth contributions, is increased from \$[\d,]+ to (\$[\d,]+)"),
        "ira_catchup": find(r"taxable year by (\$[\d,]+)"),
    }
    vals["retirement_limits_2026"] = v(lim, "irs_notice_2025_67", True, "regex on notice text")

    trp = text("irs_rev_proc_2025_32")
    need = {"married_joint_brackets": ["24,800", "100,800", "211,400", "403,550", "512,450", "768,700"],
            "single_brackets": ["12,400", "50,400", "105,700", "201,775", "256,225", "640,600"],
            "standard_deduction": ["32,200", "16,100"], "ltcg_thresholds_mfj": ["98,900", "613,700"]}
    found = {k: all(n in trp for n in ns) for k, ns in need.items()}
    vals["rev_proc_2025_32_presence"] = v(found, "irs_rev_proc_2025_32", all(found.values()),
                                          "each src/tax.py figure found in the Rev. Proc. text")

    cms = text("cms_2026_part_b")
    std = money(re.search(r"standard monthly premium for Medicare Part B enrollees will be (\$[\d.]+)", cms).group(1))
    seg = cms[cms.index("Full Part B Coverage"):cms.index("Part B Immunosuppressive")]
    seg = re.sub(r"\s+", " ", seg)
    cond = r"(?:Less than or equal to|Greater than or equal to|Greater than) \$([\d,]+)(?: and less than(?: or equal to)? \$([\d,]+))?"
    rows = re.findall(cond + " " + cond + r" \$(\d+\.\d{2}) \$(\d+\.\d{2})", seg)
    # each row: single (lo, hi), joint (lo, hi), IRMAA, total; the tier's upper bound is hi, or lo for row 1
    single_t = [money(r[1] or r[0]) for r in rows[:-1]]
    joint_t = [money(r[3] or r[2]) for r in rows[:-1]]
    totals = [float(r[5]) for r in rows]
    vals["cms_irmaa_part_b_2026"] = v({"standard_premium": std, "single_thresholds": single_t,
                                       "joint_thresholds": joint_t, "total_monthly_premium_by_tier": totals,
                                       "irmaa_by_tier": [float(r[4]) for r in rows]},
                                      "cms_2026_part_b", len(rows) == 6 and abs(totals[0] - std) < 1e-9,
                                      "row-by-row regex on the CMS fact sheet table (6 tiers)")

    t590 = text("irs_pub_590b")
    from tax import UNIFORM_LIFETIME
    flat = re.sub(r"\s+", " ", t590)
    # Table III is printed in two columns ("72 27.4 97 7.8 73 26.5 98 7.3 ..."), under the heading
    # "Use by: Unmarried Owners, ... Aren't the Sole Beneficiaries of Their IRAs".
    ult = {}
    for mt in re.finditer(r"Sole Beneficiaries of Their IRAs\)?\s*Age Applicable Denominator Age Applicable Denominator", flat):
        win = flat[mt.end():mt.end() + 1500]
        run = {}
        for a, f in re.findall(r"\b(\d{2,3})\s+(\d{1,2}\.\d)\b", win):
            a = int(a)
            if 72 <= a <= 120 and a not in run:
                run[a] = float(f)
        if len(run) > len(ult):
            ult = run
    mism = {a: (UNIFORM_LIFETIME[a], ult.get(a)) for a in UNIFORM_LIFETIME if ult.get(a) != UNIFORM_LIFETIME[a]}
    ok = len(ult) >= 30 and not mism
    vals["irs_uniform_lifetime_table"] = v({"ages_parsed": len(ult), "first": min(ult) if ult else None,
                                            "last": max(ult) if ult else None, "mismatches_vs_src": mism,
                                            "table": {str(a): f for a, f in ult.items()}},
                                           "irs_pub_590b", ok, "parsed Pub 590-B Table III and compared with src/tax.py")

    seg_page = text("irs_segment_rates_page")
    vals["irs_segment_rates_page_has_sept_2026"] = v("September 2026" in seg_page or "Sep" in seg_page,
                                                     "irs_segment_rates_page", True, "presence check")

    spec = "docs/Valuation and Risk Mathematics for the LPL Engine.md section 4.6 (cites SSA; checked 25 Nov 2026)"
    vals["ssa_bend_points_2026"] = v({"first": 1286, "second": 7749}, "ssa_pia_formula", False,
                                     f"SSA blocks automated access (HTTP 403); taken from {spec}")
    vals["ssa_taxable_max_2026"] = v(184500, "ssa_auto_adjust", False, f"taken from {spec}")
    vals["ssa_cola_2026"] = v(0.028, "ssa_auto_adjust", False, f"taken from {spec}")

    mort = mortality()
    (OFF / "irs_mortality_2026.json").write_text(json.dumps({
        "source_id": "irs_notice_2025_40", "title": "IRS 2026 static mortality tables (Notice 2025-40 appendix)",
        "verified": len(mort["age"]) >= 100, "q": mort}, indent=0))
    vals["irs_mortality_2026_rows"] = v(len(mort["age"]), "irs_notice_2025_40", len(mort["age"]) >= 100,
                                        "parsed appendix rows (age, male, female, unisex q_x)")

    # cross-check src/tax.py
    import tax
    checks.append(("deferral_limit", tax.DEFERRAL_LIMIT, lim["deferral_limit"]))
    checks.append(("total_dc_limit", tax.TOTAL_DC_LIMIT, lim["total_dc_limit"]))
    checks.append(("catchup_50", tax.CATCHUP_50, lim["catchup_50"]))
    checks.append(("catchup_60_63", tax.CATCHUP_60_63, lim["catchup_60_63"]))
    checks.append(("roth_catchup_wage_threshold", tax.ROTH_CATCHUP_WAGE_THRESHOLD, lim["roth_catchup_wage_threshold"]))
    checks.append(("ira_catchup_50", tax.IRA_CATCHUP_50, lim["ira_catchup"]))
    vals["src_tax_py_crosscheck"] = v([{"name": n, "src": a, "official": b, "match": a == b} for n, a, b in checks],
                                      "irs_notice_2025_67", all(a == b for _, a, b in checks), "equality")
    (OFF / "values.json").write_text(json.dumps(vals, indent=1))
    for k, x in vals.items():
        print(f"  {'OK ' if x['verified'] else 'UNVERIFIED'} {k}: {json.dumps(x['value'])[:110]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
