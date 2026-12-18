"""The number checker: every figure in an AI text must come from the run.

Numbers are pulled out of the AI text ($1.2M, $82,000, 32%, 0.92, 1,344, 2034 ...) and matched against every
number in the digest (and numbers written inside its strings), allowing for rounding: within 1.5% relative or half
a unit, and percentages against shares (32% matches 0.32). Small counts (0-12) are allowed. A text with an unmatched
number is not "verified"; the unmatched figures are returned so the screen can mark them.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Set

NUM = re.compile(r"(?<![\w.])(-?\$?\s?\d[\d,]*(?:\.\d+)?)\s*(%|percent|k|K|thousand|m|M|million|bn|billion)?(?![\w])")


def _values(tok: str, unit: str):
    """(value, tolerance from the precision it was written with)."""
    s = tok.replace("$", "").replace(",", "").replace(" ", "")
    try:
        x = float(s)
    except ValueError:
        return []
    dec = len(s.split(".")[1]) if "." in s else 0
    if dec:
        tol = 0.5 * 10 ** -dec
    else:
        digits = s.lstrip("-")
        tz = len(digits) - len(digits.rstrip("0")) if digits.strip("0") else 0
        tol = 0.5 * 10 ** tz if tz else 0.5
    u = (unit or "").lower()
    scale = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "bn": 1e9, "billion": 1e9}.get(u, 1.0)
    return [(x * scale, tol * scale)]


def numbers_in(text: str) -> List[Dict[str, Any]]:
    out = []
    for m in NUM.finditer(text or ""):
        tok, unit = m.group(1), m.group(2) or ""
        vals = _values(tok, unit)
        if vals:
            out.append({"text": (tok + unit).strip(), "values": vals, "percent": (unit or "").lower() in ("%", "percent")})
    return out


def _walk(x: Any, acc: Set[float]) -> None:
    if isinstance(x, bool) or x is None:
        return
    if isinstance(x, (int, float)):
        acc.add(float(x))
        if abs(x) <= 1.5:
            acc.add(float(x) * 100)
        return
    if isinstance(x, str):
        for n in numbers_in(x):
            for v, _t in n["values"]:
                acc.add(v)
                if n["percent"]:
                    acc.add(v / 100)
        return
    if isinstance(x, dict):
        for k, v in x.items():
            _walk(k, acc) if isinstance(k, str) else None
            _walk(v, acc)
    elif isinstance(x, (list, tuple)):
        for v in x:
            _walk(v, acc)


def allowed(digest: Any, extra: Iterable[Any] = ()) -> Set[float]:
    acc: Set[float] = set()
    _walk(digest, acc)
    for e in extra:
        _walk(e, acc)
    return acc


def _ok(v: float, tol: float, pool: Set[float]) -> bool:
    """v matches a run number a if a, rounded as v was written, gives v (|a - v| <= tol), or within 0.6% for
    large figures written in full."""
    if float(v).is_integer() and 0 <= v <= 12:
        return True
    for a in pool:
        if abs(a - v) <= max(tol, 1e-9) or (abs(a) >= 1000 and abs(a - v) / abs(a) <= 0.006):
            return True
    return False


def check(text: str, pool: Set[float]) -> Dict[str, Any]:
    bad = []
    for n in numbers_in(text):
        if not any(_ok(v, t, pool) for v, t in n["values"]):
            bad.append(n["text"])
    return {"verified": not bad, "unmatched": sorted(set(bad))}


def check_all(texts: Iterable[str], pool: Set[float]) -> Dict[str, Any]:
    bad: Set[str] = set()
    for t in texts:
        bad.update(check(t, pool)["unmatched"])
    return {"verified": not bad, "unmatched": sorted(bad)}


def strings(x: Any) -> List[str]:
    """Every string inside an AI answer (to check them all)."""
    out: List[str] = []
    if isinstance(x, str):
        out.append(x)
    elif isinstance(x, dict):
        for v in x.values():
            out += strings(v)
    elif isinstance(x, (list, tuple)):
        for v in x:
            out += strings(v)
    return out
