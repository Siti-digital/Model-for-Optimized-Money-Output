"""Default settings + same seed must reproduce the pre-integration baseline to 1e-9.

The baseline (tests/golden/baseline.json) was written by `python src/main.py --paths 2000` on the
commit before any new maths was added. Every new feature is opt-in, so this must keep passing.
"""
import json
import math
from pathlib import Path

from models import load_correlations, load_persona, load_products
from pipeline_trace import build_trace

ROOT = Path(__file__).resolve().parent.parent
TOL = 1e-9


def _compare(a, b, path="$", errors=None):
    errors = [] if errors is None else errors
    if len(errors) > 20:
        return errors
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a) != set(b):
            errors.append(f"{path}: keys differ {sorted(set(a) ^ set(b))[:5]}")
        for k in a.keys() & b.keys():
            _compare(a[k], b[k], f"{path}.{k}", errors)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            errors.append(f"{path}: length {len(a)} != {len(b)}")
        for i, (x, y) in enumerate(zip(a, b)):
            _compare(x, y, f"{path}[{i}]", errors)
    elif isinstance(a, bool) or isinstance(b, bool) or a is None or b is None or isinstance(a, str):
        if a != b:
            errors.append(f"{path}: {a!r} != {b!r}")
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if not (math.isclose(a, b, rel_tol=TOL, abs_tol=TOL) or (math.isnan(a) and math.isnan(b))):
            errors.append(f"{path}: {a!r} != {b!r}")
    elif a != b:
        errors.append(f"{path}: {a!r} != {b!r}")
    return errors


def test_default_run_matches_golden_baseline():
    products_path = ROOT / "data/products.json"
    persona = load_persona(str(ROOT / "data/persona.json"))
    products = load_products(str(products_path))
    trace = build_trace(persona, products, n_paths=2000, correlations=load_correlations(str(products_path)))
    got = json.loads(json.dumps(trace, default=float))
    want = json.loads((ROOT / "tests/golden/baseline.json").read_text())
    errors = _compare(got, want)
    assert not errors, "Default run drifted from baseline:\n" + "\n".join(errors[:20])
