"""Check that the review fixes (4 Dec 2026) are in place: one PASS/FAIL line per item.

    python scripts/verify_fixes.py            # repository, results file, documents
    python scripts/verify_fixes.py --live     # also the deployed Azure site
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))
LIVE = "https://172-198-75-128.sslip.io"
results = []


def check(item: str, ok: bool, detail: str = "") -> None:
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {item}" + (f"  ({detail})" if detail else ""))


def safe(item, fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        check(item, False, f"{type(e).__name__}: {e}")


def gate():
    os.environ["MOMO_GATE"] = "on"
    os.environ["MOMO_GATE_SHA256"] = hashlib.sha256(b"VERIFYCODE").hexdigest()
    from fastapi.testclient import TestClient
    from api import gate as g
    from api.server import app
    g._fails.clear()
    c = TestClient(app)
    ok = c.post("/api/gate", json={"text": "verify code"}).json().get("unlocked") is True
    cookie = c.cookies.get(g.COOKIE) or ""
    check("#1 gate: cookie holds a token, not the code", ok and "VERIFYCODE" not in cookie.upper())
    c2 = TestClient(app)
    g._fails.clear()
    codes = [c2.post("/api/gate", json={"text": "wrong"}).status_code for _ in range(g.MAX_FAILS + 1)]
    check("#1 gate: wrong guesses are limited (429)", codes[-1] == 429, f"after {g.MAX_FAILS} tries")
    g._fails.clear()
    test_src = (ROOT / "tests/test_gate.py").read_text()
    real = g._DEFAULT_SHA256  # compare hashes: the real code is never written in the repository
    words = set(re.findall(r"[A-Za-z0-9]{6,}", test_src))
    check("#1 gate: real code not in the test file",
          all(hashlib.sha256(w.upper().encode()).hexdigest() != real for w in words))
    os.environ["MOMO_GATE"] = "off"


def api_cap():
    src = (ROOT / "api/server.py").read_text()
    m = re.search(r"n_paths: int = Field\(2000, ge=100, le=(\d+)\)", src)
    check("#2 API: paths capped", bool(m) and int(m.group(1)) <= 5000, f"le={m.group(1) if m else '?'}")


def nasdaq_fee():
    import personas as pz
    from cma import load_universe
    items = load_universe()[0]
    _, extra = pz.load("reference_2_3", {p["id"] for p in items})
    ndx = next((p for p in extra if p["id"] == "NDX"), None)
    cat = next(p for p in items if p["id"] == "NDX")
    check("#3 Nasdaq fund at the client's 1.00% fee", ndx is not None and ndx["expense_ratio"] == 0.01,
          f"fee {ndx['expense_ratio'] if ndx else 'catalogue'}")
    check("#3 its return stays the consensus", ndx is not None and ndx["expected_return"] == cat["expected_return"])


def transition_headline():
    src = (ROOT / "src/pipeline_trace.py").read_text()
    led = (ROOT / "src/transition/ledger.py").read_text()
    check("#4 headline re-scored with the chosen transition", "TRANSITION_SPECS[best_c.label] = spec_t" in src)
    check("#4 'switch everything now' keeps the 1035 exchange", 'pl.kind == "exchange_1035" and i in switch_all' in led)
    mr = (ROOT / "scripts/make_results.py").read_text()
    check("#4 results rows use the same transition", "pt.TRANSITION_SPECS.get(c.label)" in mr)


def results_file():
    rows = list(csv.DictReader(open(ROOT / "results/results.csv")))
    d = json.load(open(ROOT / "results/results.json"))
    tens = {}
    for pid, v in d["personas"].items():
        w = v.get("backtest_windows") or {}
        tens[pid] = any(x.get("plan_id") == "REC" and x.get("window_years") == 10 and x.get("available")
                        for x in w.get("trailing") or [])
    # a persona can only lack it when its funds' common history is under 10 years (stated in README / report)
    short = {pid: (v.get("backtest_windows") or {}).get("test_period", {}) for pid, v in d["personas"].items()
             if not tens[pid]}
    ok = all((tp or {}).get("months", 0) < 120 for tp in short.values())
    check("#5 10-year back-test for every persona whose funds have 10 years of history", ok,
          "; ".join(f"{k}: history only from {(tp or {}).get('first_month')}" for k, tp in short.items())
          or "all personas")
    paths = {r["n_paths"] for r in rows}
    check("#11 every row uses 2,000 paths", paths == {"2000"}, f"n_paths {sorted(paths)}")
    sf = [v for v in d["personas"].values() if (v.get("risk") or {}).get("plans")]
    check("results cover all 5 personas", len(d["personas"]) == 5, f"{len(d['personas'])} personas")
    check("results: fixed 29-column schema", len(rows[0]) == 29 and "evaluation_age" in rows[0])


def bedrock_docs():
    files = ["README.md", "AI_DISCLOSURE.md", "deliverables/latex/technical_report.tex",
             "deliverables/latex/solution_design.tex", "deliverables/latex/presentation.tex"]
    missing = [f for f in files if "Bedrock" not in (ROOT / f).read_text()]
    check("#6 documents say the live demo uses Amazon Bedrock", not missing, f"missing in {missing}" if missing else "")


def shortfall_and_proposals():
    import numpy as np
    import personas as pz
    import pipeline_trace as pt
    from candidates import build_candidates
    from cma import load_universe
    from engine import correlation_matrix, evaluate, market_shocks
    from models import Candidate, Policy
    items, ov, _ = load_universe()
    d, extra = pz.load("reference_2_3", {p["id"] for p in items})
    per = pt.persona_from_dict(d)
    prods = pt.products_from_list(items + extra)
    order = list(prods)
    corr = correlation_matrix(prods, order, ov)
    sh = market_shocks(per, prods, order, corr, 200, seed=1)
    r, _ = evaluate(per, prods, Candidate("CI", per.current_weights(), Policy(ss_claim_age=67), is_ci=True), sh,
                    order, corr)
    sf = r.extra.get("shortfall") or {}
    check("#12 shortfall depth measured (not only pass/fail)", "unpaid_share_if_short" in sf,
          f"unpaid when short {sf.get('unpaid_share_if_short', 0):.0%}")
    d["additional_proposals"] = [{"label": "60/40", "weights": {"EQ": 0.6, "BD": 0.4}}]
    rows = build_candidates(pt.persona_from_dict(d), prods, order, corr)
    rows = rows[0] if isinstance(rows, tuple) else rows
    check("#14 several client proposals compared", any(x["id"] == "PI2" for x in rows))


def fisher():
    src = (ROOT / "src/cma.py").read_text()
    check("#17 real returns compound inflation (Fisher)", "(1 + comp) * (1 + infl) - 1" in src)


def documents():
    import pypdf
    lim = {"solution_design": 5, "technical_report": 10, "client_proposal": 5, "presentation": 12}
    for f, n in lim.items():
        p = ROOT / "submission" / f"{f}.pdf"
        k = len(pypdf.PdfReader(str(p)).pages) if p.exists() else 0
        check(f"deliverable {f}.pdf within limit", 0 < k <= n, f"{k} of {n} pages")
    z = ROOT / "submission/MID_LPLFINANCIAL_3089.zip"
    check("submission zip present", z.exists())
    tr = (ROOT / "deliverables/latex/technical_report.tex").read_text()
    check("#9 #10 #15 #16 #18 disclosed in the Technical Report",
          all(s in tr for s in ("risk aversion is diluted", "Income before retirement", "Couples without spouse",
                                "step-up", "cash reserve")))


def git_sync():
    def out(*a):
        return subprocess.run(a, cwd=ROOT, capture_output=True, text=True).stdout.strip()
    subprocess.run(["git", "fetch", "-q", "origin"], cwd=ROOT)
    local, remote = out("git", "rev-parse", "HEAD"), out("git", "rev-parse", "origin/main")
    dirty = [l for l in out("git", "status", "--short").splitlines() if not l.startswith("??")]
    check("GitHub Siti-digital/Model-for-Optimized-Money-Output main = local, nothing uncommitted", local == remote and not dirty,
          f"local {local[:7]} github {remote[:7]}, {len(dirty)} uncommitted")


def live():
    import urllib.request
    ok = urllib.request.urlopen(LIVE + "/api/health", timeout=15).status == 200
    check("live site responds", ok)
    try:
        urllib.request.urlopen(LIVE + "/api/personas", timeout=15)
        locked = False
    except Exception as e:  # noqa: BLE001
        locked = "401" in str(e)
    check("live site: engine locked without the code", locked)
    dep = subprocess.run(["ssh", "-i", os.path.expanduser("~/.ssh/momo_azure"), "-o", "BatchMode=yes",
                          "-o", "ConnectTimeout=10", "azureuser@172.198.75.128", "cat ~/momo/DEPLOYED_COMMIT"],
                         capture_output=True, text=True).stdout.strip()
    head = subprocess.run(["git", "rev-parse", "--short", "origin/main"], cwd=ROOT, capture_output=True,
                          text=True).stdout.strip()
    check("live site runs the latest GitHub commit", bool(dep) and head.startswith(dep[:7]),
          f"deployed {dep or '?'}, github {head}")


if __name__ == "__main__":
    for name, fn in [("gate", gate), ("api", api_cap), ("nasdaq", nasdaq_fee), ("transition", transition_headline),
                     ("results", results_file), ("bedrock", bedrock_docs), ("engine", shortfall_and_proposals),
                     ("fisher", fisher), ("documents", documents), ("git", git_sync)]:
        safe(name, fn)
    if "--live" in sys.argv:
        safe("live", live)
    print(f"\n{sum(results)} of {len(results)} checks pass")
    sys.exit(0 if all(results) else 1)
