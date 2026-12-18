"""Proposal store, validation and audit log for the product-catalogue agent.

The agent never writes the catalogue. It writes PROPOSALS to data/universe/_proposals.json. A person approves or
rejects each one through the API; approval merges it into data/universe/agent_added.json (new products) or into the
product's own file (updates), after re-running the duplicate check and the schema check, and rolls back if
src/cma.load_universe() no longer loads. Files whose name starts with "_" are not loaded as universe files.
Every change is appended to data/universe/_agent_log.jsonl (when, who, what; no secrets).
"""
from __future__ import annotations

import copy
import difflib
import json
import re
import statistics
import threading
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent.parent
UNIVERSE_DIR = ROOT / "data" / "universe"
PRODUCTS_PATH = ROOT / "data" / "products.json"
PROPOSALS_PATH = UNIVERSE_DIR / "_proposals.json"
LOG_PATH = UNIVERSE_DIR / "_agent_log.jsonl"
ADDED_PATH = UNIVERSE_DIR / "agent_added.json"
ADDED_GROUP = "Added by the AI assistant (approved proposals)"

CATEGORIES = ("Cash", "US equity", "International equity", "Sector & factor equity", "Real estate", "Core bonds",
              "Credit", "International bonds", "Municipal bonds", "Balanced", "Gold & commodities", "Alternatives",
              "Digital assets", "Annuities & insurance", "Bank & government savings", "Legacy & concentrated")
VEHICLES = ("ETF", "Mutual fund", "Closed-end fund", "Variable annuity", "Fixed annuity", "Fixed indexed annuity",
            "Income annuity", "Commodity pool", "Bank deposit", "Savings bond", "Individual stock", "Stable value",
            "Collective trust")
# Numeric fields the agent may set or update, with the largest plausible value (decimal fractions).
NUMERIC_FIELDS = {"expense_ratio": 0.10, "dividend_yield": 0.30, "front_load": 0.10, "exit_charge": 0.30,
                  "guarantee.rate": 0.20, "guarantee.cap": 1.0, "guarantee.payout_rate": 0.30}
LIST_FIELDS = {"surrender_schedule"}
DISAGREE_REL = 0.10          # flag when sources differ by more than 10% (max - min relative to the median)
MIN_SOURCES = 3
LARGE_CHANGE = 0.5            # flag an update that moves a number by more than 50% of its old value
_LOCK = threading.RLock()


def today() -> str:
    return date.today().isoformat()


# ------------------------------------------------------------------ files

def _read(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default


def _write(path: Path, data: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(path)


def audit(actor: str, action: str, **details: Any) -> None:
    rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "actor": actor, "action": action, **details}
    with _LOCK:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def read_log(limit: int = 100) -> List[Dict[str, Any]]:
    if not LOG_PATH.exists():
        return []
    lines = LOG_PATH.read_text().splitlines()[-limit:]
    return [json.loads(x) for x in lines if x.strip()]


# ------------------------------------------------------------------ catalogue access

def _universe_files() -> List[Path]:
    files = [PRODUCTS_PATH]
    files += sorted(f for f in UNIVERSE_DIR.glob("*.json") if not f.name.startswith("_"))
    return files


def all_products() -> List[Dict[str, Any]]:
    """Raw products (before assumptions are applied) from every catalogue file."""
    out = []
    for f in _universe_files():
        out.extend(_read(f, {}).get("products", []))
    return out


def ticker_of(p: Dict[str, Any]) -> str:
    rf = str(p.get("representative_fund", ""))
    head = rf.split(" - ")[0].strip()
    return head.upper() if re.fullmatch(r"[A-Za-z][A-Za-z0-9.\-]{0,9}", head) else ""


def fund_name_of(p: Dict[str, Any]) -> str:
    rf = str(p.get("representative_fund", ""))
    return rf.split(" - ", 1)[1].strip() if " - " in rf else rf


def _norm(s: str) -> str:
    s = re.sub(r"[^a-z0-9 ]", " ", s.lower())
    stop = {"etf", "fund", "the", "of", "inc", "trust", "shares", "index", "ishares", "vanguard", "spdr", "schwab"}
    return " ".join(w for w in s.split() if w not in stop)


def find_duplicates(ticker: str, name: str, products: Optional[List[Dict[str, Any]]] = None,
                    ignore_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Exact ticker matches (representative fund or id) and fuzzy name matches against ALL products."""
    products = products if products is not None else all_products()
    t = (ticker or "").strip().upper()
    nn = _norm(name or "")
    hits = []
    for p in products:
        if ignore_id and p.get("id") == ignore_id:
            continue
        why, score = [], 0.0
        if t and (ticker_of(p) == t or str(p.get("id", "")).upper() == t):
            why.append("same ticker"); score = 1.0
        if nn:
            for cand in (_norm(p.get("name", "")), _norm(fund_name_of(p))):
                if not cand:
                    continue
                r = difflib.SequenceMatcher(None, nn, cand).ratio()
                a, b = set(nn.split()), set(cand.split())
                jac = len(a & b) / max(1, len(a | b))
                s = max(r, jac)
                if s >= 0.75:
                    why.append(f"similar name ({s:.0%})"); score = max(score, s)
                    break
        if why:
            hits.append({"id": p["id"], "name": p.get("name"), "representative_fund": p.get("representative_fund"),
                         "reason": "; ".join(why), "score": round(score, 2)})
    return sorted(hits, key=lambda h: -h["score"])


# ------------------------------------------------------------------ multi-source numbers

def aggregate(field: str, entries: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Median of the sources, with the disagreement and low-confidence flags.
    Scalar fields take the median; list fields (surrender_schedule) take the element-wise median."""
    if not entries:
        raise ValueError(f"{field}: no source values")
    vals = [e["value"] for e in entries]
    n = len(vals)
    if field in LIST_FIELDS:
        if len({len(v) for v in vals}) != 1:
            raise ValueError(f"{field}: the sources give schedules of different lengths")
        used = [statistics.median(col) for col in zip(*vals)]
        spread = max(((max(c) - min(c)) / abs(statistics.median(c)) if statistics.median(c) else (max(c) - min(c)))
                     for c in zip(*vals))
    else:
        used = statistics.median(vals)
        med = abs(used)
        spread = (max(vals) - min(vals)) / med if med > 1e-12 else (0.0 if max(vals) - min(vals) < 1e-12 else 9.99)
    return {"value_used": used, "value_rule": f"median of {n} source{'s' if n != 1 else ''}",
            "n_sources": n, "spread": round(spread, 4), "disagreement": bool(spread > DISAGREE_REL and n > 1),
            "low_confidence": n < MIN_SOURCES}


def _clean_entry(e: Dict[str, Any], field: str) -> Dict[str, Any]:
    v = e.get("value")
    if field in LIST_FIELDS:
        if not isinstance(v, list) or not v or not all(isinstance(x, (int, float)) and 0 <= x <= 1 for x in v):
            raise ValueError(f"{field}: each source value must be a list of fractions between 0 and 1")
    else:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError(f"{field}: source value must be a number, got {v!r}")
        mx = NUMERIC_FIELDS[field]
        if not 0 <= v <= mx:
            raise ValueError(f"{field}: {v!r} is outside 0..{mx}. Use a decimal fraction (0.03% is 0.0003).")
    url = str(e.get("url", ""))
    if not re.match(r"https?://", url):
        raise ValueError(f"{field}: each source needs an http(s) url")
    src = str(e.get("source", "")).strip()
    if not src:
        raise ValueError(f"{field}: each source needs a name (e.g. 'Vanguard prospectus')")
    host = re.sub(r"^www\.", "", re.sub(r"^https?://", "", url).split("/")[0].lower())
    site = host.rsplit(".", 2)[-2] if host.count(".") >= 1 else host  # "businessquant" from businessquant.com
    if site and site not in re.sub(r"[^a-z0-9]", "", src.lower()):
        src = f"{src} [page is on {host}]"  # the model's label does not match the site it cited
    out = {"value": v, "source": src, "url": url, "host": host, "retrieved": e.get("retrieved") or today()}
    for k in ("note", "verified_in_text"):
        if e.get(k) is not None:
            out[k] = e[k]
    return out


def build_field(field: str, entries: List[Dict[str, Any]]) -> Dict[str, Any]:
    if field not in NUMERIC_FIELDS and field not in LIST_FIELDS:
        raise ValueError(f"{field!r} cannot be set by the agent; allowed: {sorted(list(NUMERIC_FIELDS) + list(LIST_FIELDS))}")
    clean = [_clean_entry(e, field) for e in entries]
    urls = [c["url"] for c in clean]
    if len(set(urls)) < len(urls):
        raise ValueError(f"{field}: two entries share the same URL; sources must be independent")
    agg = aggregate(field, clean)
    return {"field": field, "entries": clean, **agg}


# ------------------------------------------------------------------ validation

def validate_product(p: Dict[str, Any]) -> List[str]:
    """Schema problems of a new product (data/universe/README.md), as a list of messages."""
    from cma import METHODS, load_cma
    from models import ASSET_CLASSES, TAX_CLASSES
    errs = []
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,11}", str(p.get("id", ""))):
        errs.append("id must be 2-12 chars, UPPERCASE letters/digits/underscore, starting with a letter")
    for k in ("name", "category", "vehicle", "representative_fund", "asset_class", "tax_class", "source"):
        if not p.get(k):
            errs.append(f"missing {k}")
    if p.get("category") and p["category"] not in CATEGORIES:
        errs.append(f"category must be one of {list(CATEGORIES)}")
    if p.get("vehicle") and p["vehicle"] not in VEHICLES:
        errs.append(f"vehicle must be one of {list(VEHICLES)}")
    if p.get("tax_class") and p["tax_class"] not in TAX_CLASSES:
        errs.append(f"tax_class must be one of {list(TAX_CLASSES)}")
    if p.get("asset_class") and p["asset_class"] not in ASSET_CLASSES:
        errs.append(f"asset_class must be one of {list(ASSET_CLASSES)}")
    for k, mx in (("expense_ratio", 0.10), ("exit_charge", 0.30), ("front_load", 0.10), ("dividend_yield", 0.30)):
        if k in p and not (isinstance(p[k], (int, float)) and 0 <= p[k] <= mx):
            errs.append(f"{k} must be a fraction between 0 and {mx}")
    for k in ("expense_ratio", "exit_charge"):
        if k not in p:
            errs.append(f"missing {k}")
    for k in ("open_to_new_money", "single_commodity"):
        if not isinstance(p.get(k), bool):
            errs.append(f"{k} must be true or false")
    a = p.get("assumptions")
    if not isinstance(a, dict) or a.get("method") not in METHODS:
        errs.append(f"assumptions.method must be one of {METHODS}")
    elif a["method"] == "jpm":
        classes = load_cma()["asset_classes"]
        mapping = a.get("blend") or a.get("class")
        names = [mapping] if isinstance(mapping, str) else list((mapping or {}).keys())
        bad = [n for n in names if n not in classes]
        if not names or bad:
            import difflib
            near = [k for b in (bad or [""]) for k in difflib.get_close_matches(b, list(classes), n=6, cutoff=0.3)]
            errs.append(f"unknown asset class {bad or names!r}. Valid keys include: "
                        + ", ".join(dict.fromkeys(near)) + "; call list_asset_classes() for all "
                        + f"{len(classes)} keys (broad U.S. stock market funds: us_large_cap; total bond market: us_aggregate)")
        if isinstance(mapping, dict) and abs(sum(mapping.values()) - 1) > 1e-6:
            errs.append("assumptions.blend weights must sum to 1")
    elif a["method"] == "capm":
        for k in ("proxy_ticker", "beta", "volatility", "corr_us_large_cap"):
            if k not in a:
                errs.append(f"capm assumptions missing {k}")
    return errs


def _with_fills(p: Dict[str, Any]) -> Dict[str, Any]:
    """Fill expected_return / volatility / corr_equity from the assumptions block (src/cma.py)."""
    from cma import apply_cma, load_cma
    out, _, _ = apply_cma([copy.deepcopy(p)], [], load_cma())
    return out[0]


# ------------------------------------------------------------------ proposals

def list_proposals() -> List[Dict[str, Any]]:
    return _read(PROPOSALS_PATH, {"proposals": []}).get("proposals", [])


def _save_proposals(items: List[Dict[str, Any]]) -> None:
    _write(PROPOSALS_PATH, {"_note": "Pending proposals from the AI assistant. Not loaded as universe data.",
                            "proposals": items})


def _add(prop: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        items = list_proposals()
        prop = {"id": "P" + uuid.uuid4().hex[:8], "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "status": "pending", **prop}
        items.append(prop)
        _save_proposals(items)
    audit("agent", "propose", proposal=prop["id"], kind=prop["kind"],
          target=prop.get("product", {}).get("id") or prop.get("product_id"), conversation=prop.get("conversation"))
    return prop


def create_new_product_proposal(product: Dict[str, Any], fields: Dict[str, Dict[str, Any]],
                                conversation: Optional[str] = None, summary: str = "") -> Dict[str, Any]:
    """`product` holds the non-sourced fields plus the assumptions; `fields` maps numeric field -> build_field(...)."""
    p = copy.deepcopy(product)
    for f, b in fields.items():
        p[f] = b["value_used"]
    p["sources"] = {f: b["entries"] for f, b in fields.items()}
    p["value_rule"] = {f: b["value_rule"] for f, b in fields.items()}
    p["source_flags"] = {f: {"disagreement": b["disagreement"], "low_confidence": b["low_confidence"],
                             "spread": b["spread"]} for f, b in fields.items()}
    errs = validate_product(p)
    if errs:
        raise ValueError("; ".join(errs))
    ids = {x["id"] for x in all_products()}
    if p["id"] in ids:
        raise ValueError(f"id {p['id']} already exists")
    dups = find_duplicates(ticker_of(p), p["name"])
    if dups:
        raise ValueError(f"duplicate of existing products: {[d['id'] for d in dups]}")
    if any(x.get("kind") == "new_product" and x["product"]["id"] == p["id"] for x in list_proposals()):
        raise ValueError(f"a pending proposal for {p['id']} already exists")
    return _add({"kind": "new_product", "product": p, "summary": summary, "conversation": conversation})


def create_update_proposal(product_id: str, field: str, built: Dict[str, Any], conversation: Optional[str] = None,
                           summary: str = "") -> Dict[str, Any]:
    prod = next((x for x in all_products() if x["id"] == product_id), None)
    if prod is None:
        raise ValueError(f"unknown product id {product_id!r}")
    old = prod
    for part in field.split("."):
        old = old.get(part) if isinstance(old, dict) else None
    new = built.get("value_used")
    change = None
    if isinstance(old, (int, float)) and isinstance(new, (int, float)) and not isinstance(old, bool):
        change = (new - old) / abs(old) if old else (0.0 if new == old else None)
    return _add({"kind": "update", "product_id": product_id, "product_name": prod.get("name"),
                 "representative_fund": prod.get("representative_fund"), "field": field,
                 "old_value": old, "new": built, "relative_change": change,
                 "large_change": bool(change is not None and abs(change) > LARGE_CHANGE),
                 "summary": summary, "conversation": conversation})


def _locate(product_id: str) -> Tuple[Path, Dict[str, Any], Dict[str, Any]]:
    for f in _universe_files():
        data = _read(f, {})
        for p in data.get("products", []):
            if p.get("id") == product_id:
                return f, data, p
    raise ValueError(f"unknown product id {product_id!r}")


def _check_loads() -> None:
    from cma import load_universe
    load_universe()


def approve(proposal_id: str, actor: str = "user") -> Dict[str, Any]:
    with _LOCK:
        items = list_proposals()
        prop = next((x for x in items if x["id"] == proposal_id), None)
        if prop is None:
            raise KeyError(proposal_id)
        # Snapshot every file we may touch so a failed validation leaves the catalogue unchanged.
        snap = {f: (f.read_text() if f.exists() else None) for f in _universe_files() + [ADDED_PATH]}
        try:
            if prop["kind"] == "new_product":
                result = _apply_new(prop)
            else:
                result = _apply_update(prop)
            _check_loads()
        except Exception as e:
            for f, t in snap.items():
                if t is None:
                    f.unlink(missing_ok=True)
                else:
                    f.write_text(t)
            audit(actor, "approve_failed", proposal=proposal_id, error=str(e)[:300])
            raise ValueError(f"Approval rejected, catalogue unchanged: {e}")
        _save_proposals([x for x in items if x["id"] != proposal_id])
    audit(actor, "approve", proposal=proposal_id, kind=prop["kind"], result=result)
    return {"approved": proposal_id, **result}


def _apply_new(prop: Dict[str, Any]) -> Dict[str, Any]:
    p = copy.deepcopy(prop["product"])
    errs = validate_product(p)
    if errs:
        raise ValueError("; ".join(errs))
    if any(x["id"] == p["id"] for x in all_products()):
        raise ValueError(f"id {p['id']} already exists in the catalogue")
    dups = find_duplicates(ticker_of(p), p["name"])
    if dups:
        raise ValueError(f"duplicate of {[d['id'] for d in dups]}")
    p = _with_fills(p)
    p.pop("corr_equity", None)  # derived by the loader on every load
    data = _read(ADDED_PATH, {"_note": "Products approved from the AI assistant's proposals. Each carries its per-source "
                                       "numbers in `sources`.", "group": ADDED_GROUP, "products": []})
    data["products"].append(p)
    _write(ADDED_PATH, data)
    return {"added": p["id"], "file": ADDED_PATH.name}


def _apply_update(prop: Dict[str, Any]) -> Dict[str, Any]:
    f, data, p = _locate(prop["product_id"])
    field, new = prop["field"], prop["new"]
    target = p
    parts = field.split(".")
    for part in parts[:-1]:
        target = target.setdefault(part, {})
    target[parts[-1]] = new["value_used"]
    p.setdefault("sources", {})[field] = new["entries"]
    p.setdefault("value_rule", {})[field] = new["value_rule"]
    p.setdefault("source_flags", {})[field] = {"disagreement": new["disagreement"],
                                               "low_confidence": new["low_confidence"], "spread": new["spread"]}
    p["source"] = (p.get("source", "") + f" Updated {today()}: {field} = {new['value_used']} ({new['value_rule']}: "
                   + ", ".join(e["url"] for e in new["entries"]) + ").").strip()
    _write(f, data)
    return {"updated": prop["product_id"], "field": field, "value": new["value_used"], "file": f.name}


def reject(proposal_id: str, actor: str = "user", reason: str = "") -> Dict[str, Any]:
    with _LOCK:
        items = list_proposals()
        prop = next((x for x in items if x["id"] == proposal_id), None)
        if prop is None:
            raise KeyError(proposal_id)
        _save_proposals([x for x in items if x["id"] != proposal_id])
    audit(actor, "reject", proposal=proposal_id, kind=prop["kind"], reason=reason[:200])
    return {"rejected": proposal_id}
