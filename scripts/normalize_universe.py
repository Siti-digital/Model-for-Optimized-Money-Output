"""Switch products that quote a J.P. Morgan row through the "provider" method to the direct "jpm" method.

When a J.P. Morgan row was not yet in data/cma.json, product files used
  {"method": "provider", "provider": "J.P. Morgan 2027 LTCMA", "arithmetic": .., "volatility": .., "correlation_proxy": ..}
Now that every J.P. Morgan class is in cma.json, those products should use the row itself (exact correlations
instead of a proxy's). A product is converted only when its arithmetic return and volatility match exactly one
J.P. Morgan class. Prints what changed. Usage: python3 scripts/normalize_universe.py [--dry-run] [file.json ...]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
cma = json.loads((ROOT / "data" / "cma.json").read_text())
dry = "--dry-run" in sys.argv
only = [a for a in sys.argv[1:] if a.endswith(".json")]  # optional: limit to these file names


def match(a: dict):
    arith = a.get("arithmetic")
    vol = a.get("volatility")
    if arith is None or vol is None:
        return None
    hits = [k for k, v in cma["asset_classes"].items()
            if abs(v["arithmetic"] - float(arith)) < 5e-5 and abs(v["volatility"] - float(vol)) < 5e-5]
    return hits[0] if len(hits) == 1 else None


for f in sorted((ROOT / "data" / "universe").glob("*.json")):
    if only and f.name not in only:
        continue
    data = json.loads(f.read_text())
    changed = 0
    for p in data.get("products", []):
        a = p.get("assumptions", {})
        if a.get("method") != "provider" or "j.p. morgan" not in str(a.get("provider", "")).lower():
            continue
        k = match(a)
        if not k:
            print(f"  {f.name}: {p['id']} — no unique J.P. Morgan class match, left as provider")
            continue
        p["assumptions"] = {"method": "jpm", "class": k,
                            "note": f"J.P. Morgan 2027 LTCMA row '{cma['asset_classes'][k]['jpm_row']}' "
                                    f"(was provider method with a correlation proxy)"}
        changed += 1
        print(f"  {f.name}: {p['id']} -> jpm class {k}")
    if changed and not dry:
        f.write_text(json.dumps(data, indent=2) + "\n")
print("dry run" if dry else "done")
