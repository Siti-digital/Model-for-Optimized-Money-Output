"""Acceptance: every number an analysis consumes traces to the manifest or to an is_synthetic assumption."""
import json
import re
import subprocess
from pathlib import Path

import pytest

import snapshots as snap
from analysis import run_analysis
from personas import load

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def tr():
    per, prods, corr, _ = load("reference_2_3")
    return run_analysis(per, prods, corr, n_paths=150, step=0.25, models=("normal", "bootstrap"))


def test_series_and_assumptions_all_registered(tr):
    man = snap.manifest()
    assumed = snap.assumptions()
    prov = tr["provenance"]
    assert prov["series"] and prov["assumptions"]
    for r in prov["series"]:
        assert r["series_id"] in man, r["series_id"]
    for a in prov["assumptions"]:
        assert a["is_synthetic"] and (a["id"] in assumed or a["id"].startswith(("product_", "academic_"))), a["id"]
    assert "ALT" in prov["synthetic_products"]


def test_every_cma_product_number_has_a_source(tr):
    for row in tr["cma"]["products"]:
        if row["is_synthetic"]:
            assert f"product_{row['product_id']}_legacy" in {a["id"] for a in tr["provenance"]["assumptions"]}
        elif row["proxy"]:
            for t in row["proxy"]:
                sid = t if t.startswith("FRED:") else f"YF:{t}"
                assert sid.replace("FRED:", "") in snap.manifest() or sid in snap.manifest()


def test_no_api_keys_in_tracked_files():
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split()
    # "SECRET..." is the scrub unit test's placeholder; scripts/check_secrets.py checks the real .env values
    pat = re.compile(r"(api_key|registrationkey|UserID)=(?!SECRET)[A-Za-z0-9]{8,}", re.I)
    hits = [f for f in files if (ROOT / f).is_file() and (ROOT / f).stat().st_size < 30_000_000
            and pat.search((ROOT / f).read_text(errors="ignore"))]
    assert not hits, hits
