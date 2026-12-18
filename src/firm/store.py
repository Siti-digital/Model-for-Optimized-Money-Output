"""The firm's database: clients, analysis runs (with their full results), AI results and an audit log.

Postgres in production (DATABASE_URL, e.g. a Neon database), SQLite in a local file otherwise (tests, offline
development). The web server and the engine machine share one database, so a run started from any page, by the
advisor or by the assistant, is found again after a reload, a restart or on another computer.

Tables
  clients     one row per client household: profile (the engine's persona), optional policy override, notes, tags
  runs        one row per analysis: request, status and progress while running, the full result (gzip) when done,
              and a small summary (verdict, recommended plan, success rates) for lists
  ai_results  narrative, review, Q&A, what-if and compliance results attached to a run
  audit       who did what and when (advisor or assistant)
  agent_sessions / agent_events   the assistant's conversations and the event log of each assistant run
  actions     changes the assistant proposed and the advisor approved or declined (nothing changes before approval)
  attachments files read by the assistant; linked to the client that was open, they are the client's documents
"""
from __future__ import annotations

import contextlib
import gzip
import json
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import (JSON, BigInteger, Column, DateTime, ForeignKey, Index, Integer, LargeBinary, MetaData, String,
                        Table, Text, create_engine, delete, func, insert, or_, select, update)
from sqlalchemy.dialects.postgresql import JSONB

from forksafe import db_call

ROOT = Path(__file__).resolve().parent.parent.parent
JSONT = JSON().with_variant(JSONB(), "postgresql")
md = MetaData()

clients = Table(
    "clients", md,
    Column("id", String(32), primary_key=True),
    Column("name", String(200), nullable=False),
    Column("persona", JSONT, nullable=False),
    Column("policy", JSONT),
    Column("products", JSONT),                      # products only this client holds (legacy funds, annuities)
    Column("notes", Text, default=""),
    Column("tags", JSONT, default=list),
    Column("advisor", String(120), default=""),
    Column("status", String(16), nullable=False, default="active"),  # active | archived
    Column("settings", JSONT),                      # client-level app settings: run settings, policy on/off
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
runs = Table(
    "runs", md,
    Column("id", String(64), primary_key=True),
    Column("client_id", String(32), ForeignKey("clients.id", ondelete="SET NULL"), index=True),
    Column("status", String(16), nullable=False),  # queued | running | done | error | interrupted
    Column("source", String(16), default="ui"),    # ui | assistant | api
    Column("label", String(200), default=""),
    Column("note", Text, default=""),
    Column("starred", Integer, default=0),
    Column("settings", JSONT),                      # n_paths, method, scenario, seed ...
    Column("request", LargeBinary),                 # gzip JSON: exactly what was sent to the engine
    Column("progress", JSONT),
    Column("summary", JSONT),
    Column("trace", LargeBinary),                   # gzip JSON: the full result
    Column("error", Text),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("started_at", DateTime(timezone=True)),
    Column("finished_at", DateTime(timezone=True)),
    Column("seconds", Integer),
    Index("ix_runs_created", "created_at"),
)
ai_results = Table(
    "ai_results", md,
    Column("id", String(32), primary_key=True),
    Column("run_id", String(64), ForeignKey("runs.id", ondelete="CASCADE"), index=True),
    Column("task", String(32), nullable=False),
    Column("args", JSONT),
    Column("status", String(16), nullable=False),
    Column("result", JSONT),
    Column("error", Text),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("finished_at", DateTime(timezone=True)),
)
audit_log = Table(
    "audit", md,
    Column("id", BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True),
    Column("ts", DateTime(timezone=True), nullable=False),
    Column("actor", String(32), nullable=False),     # advisor | assistant | system
    Column("action", String(64), nullable=False),
    Column("client_id", String(32), index=True),
    Column("run_id", String(64)),
    Column("detail", JSONT),
)
agent_sessions = Table(
    "agent_sessions", md,
    Column("id", String(40), primary_key=True),
    Column("kind", String(16), nullable=False, default="catalogue"),
    Column("title", String(200), default=""),
    Column("data", JSONT, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
agent_events = Table(
    "agent_events", md,
    Column("id", BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True),
    Column("run_id", String(64), nullable=False, index=True),
    Column("seq", Integer, nullable=False),
    Column("event", JSONT, nullable=False),
)

attachments = Table(
    "attachments", md,
    Column("id", String(32), primary_key=True),
    Column("name", String(300), nullable=False),
    Column("kind", String(16), nullable=False),     # pdf | sheet | text | image
    Column("mime", String(120)),
    Column("size", Integer),
    Column("text", Text),                           # what the assistant reads
    Column("note", Text),
    Column("preview", LargeBinary),                 # small JPEG for images (shown in the chat)
    Column("client_id", String(32), index=True),    # the client it belongs to (their documents)
    Column("created_at", DateTime(timezone=True), nullable=False),
)
actions = Table(
    "actions", md,
    Column("id", String(32), primary_key=True),
    Column("client_id", String(32), index=True),
    Column("run_id", String(64)),
    Column("session_id", String(40)),
    Column("agent_run", String(64)),                # the assistant run that proposed it
    Column("kind", String(40), nullable=False),     # update_client | set_holdings | set_risk_answers | ...
    Column("args", JSONT, nullable=False),
    Column("title", String(300), nullable=False),
    Column("detail", JSONT),                        # what will change, shown on the approval card
    Column("status", String(16), nullable=False),   # pending | done | declined | failed
    Column("result", JSONT),
    Column("error", Text),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("decided_at", DateTime(timezone=True)),
)

# Columns added after a table was first created: create_all does not add them, so they are added here.
_ADDED_COLUMNS = {"clients": [("settings", "JSON")], "attachments": [("client_id", "VARCHAR(32)")]}

_ENGINE = None
_LOCK = threading.Lock()


def database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    if not url:
        p = Path(os.environ.get("FIRM_DB", ROOT / "data" / "firm" / "firm.db"))
        p.parent.mkdir(parents=True, exist_ok=True)
        url = f"sqlite:///{p}"
    return url


class _Guarded:
    """The SQLAlchemy engine, with every connection held under forksafe's shared lock (see src/forksafe.py)."""

    def __init__(self, eng) -> None:
        self.raw = eng
        self.dialect = eng.dialect

    @contextlib.contextmanager
    def begin(self):
        with db_call(), self.raw.begin() as c:
            yield c

    @contextlib.contextmanager
    def connect(self):
        with db_call(), self.raw.connect() as c:
            yield c

    def dispose(self, close: bool = True) -> None:
        self.raw.dispose(close=close)


def _after_fork_in_child() -> None:
    # A forked solver worker must never reuse (or close) the parent's database connections.
    if _ENGINE is not None:
        try:
            _ENGINE.dispose(close=False)
        except Exception:  # noqa: BLE001
            pass


os.register_at_fork(after_in_child=_after_fork_in_child)


def engine():
    global _ENGINE
    with _LOCK:
        if _ENGINE is None:
            url = database_url()
            kw: Dict[str, Any] = {"future": True}
            if url.startswith("sqlite"):
                kw["connect_args"] = {"check_same_thread": False, "timeout": 30}
            else:
                # Neon closes idle connections and scales to zero: check each connection before use
                kw.update(pool_pre_ping=True, pool_size=5, max_overflow=5, pool_recycle=300)
            raw = create_engine(url, **kw)
            with db_call():
                md.create_all(raw)
                _migrate(raw)
            _ENGINE = _Guarded(raw)
        return _ENGINE


def _migrate(raw) -> None:
    from sqlalchemy import inspect, text
    insp = inspect(raw)
    for table, cols in _ADDED_COLUMNS.items():
        have = {c["name"] for c in insp.get_columns(table)}
        for name, typ in cols:
            if name not in have:
                if raw.dialect.name == "postgresql" and typ == "JSON":
                    typ = "JSONB"
                with raw.begin() as c:
                    c.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {typ}"))


def reset_engine() -> None:
    """For tests: forget the engine so the next call reads DATABASE_URL / FIRM_DB again."""
    global _ENGINE
    with _LOCK:
        if _ENGINE is not None:
            _ENGINE.dispose()
        _ENGINE = None


def backend() -> str:
    return engine().dialect.name  # "postgresql" | "sqlite"


def now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(d: Optional[datetime]) -> Optional[str]:
    if d is None:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.isoformat()


def _gz(x: Any) -> bytes:
    return gzip.compress(json.dumps(x, default=str, separators=(",", ":")).encode(), 6)


def _ungz(b: Optional[bytes]) -> Any:
    return json.loads(gzip.decompress(b)) if b else None


def new_id(n: int = 12) -> str:
    return uuid.uuid4().hex[:n]


# ---------------------------------------------------------------- audit

def audit(actor: str, action: str, client_id: Optional[str] = None, run_id: Optional[str] = None,
          detail: Optional[Dict[str, Any]] = None) -> None:
    with engine().begin() as c:
        c.execute(insert(audit_log).values(ts=now(), actor=actor, action=action, client_id=client_id, run_id=run_id,
                                           detail=detail or {}))


_AUDIT_KINDS = {"changes": ("client.%", "action.%"), "documents": ("document.%",), "ai": ("ai.%",)}


def _audit_filter(q, client_id: Optional[str], kind: Optional[str]):
    if client_id:
        q = q.where(audit_log.c.client_id == client_id)
    if kind in _AUDIT_KINDS:
        q = q.where(or_(*[audit_log.c.action.like(p) for p in _AUDIT_KINDS[kind]]))
    return q


def list_audit(client_id: Optional[str] = None, limit: int = 100, offset: int = 0,
               kind: Optional[str] = None) -> List[Dict[str, Any]]:
    """Newest first. kind narrows to "changes" (client and approval entries), "documents" or "ai"."""
    q = _audit_filter(select(audit_log), client_id, kind).order_by(audit_log.c.id.desc())
    q = q.limit(max(1, min(limit, 500))).offset(max(0, offset))
    with engine().connect() as c:
        return [{**dict(r._mapping), "ts": _iso(r.ts)} for r in c.execute(q)]


def count_audit(client_id: Optional[str] = None, kind: Optional[str] = None) -> int:
    with engine().connect() as c:
        return int(c.execute(_audit_filter(select(func.count()).select_from(audit_log), client_id, kind)).scalar() or 0)


# ---------------------------------------------------------------- clients

def _norm(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: _norm(x) for k, x in sorted(v.items()) if not str(k).startswith("_") and x is not None}
    if isinstance(v, list):
        return [_norm(x) for x in v]
    if isinstance(v, float):
        return round(v, 6) if v != int(v) else int(v)
    return v


def persona_hash(persona: Optional[Dict[str, Any]]) -> Optional[str]:
    """A fingerprint of what an analysis depends on in the profile (not the name), to tell whether the profile
    changed since the client's last analysis."""
    if not isinstance(persona, dict):
        return None
    import hashlib
    body = json.dumps(_norm({k: v for k, v in persona.items() if k != "name"}), sort_keys=True, default=str)
    return hashlib.sha1(body.encode()).hexdigest()[:16]


def _client_row(r, last: Optional[Dict[str, Any]] = None, n_runs: int = 0) -> Dict[str, Any]:
    p = r.persona or {}
    ran = ((last or {}).get("settings") or {}).get("persona_hash")
    total = sum(float(h.get("value", 0) or 0) for h in p.get("current_portfolio", []) or []) or None
    return {"id": r.id, "name": r.name, "status": r.status, "notes": r.notes or "", "tags": r.tags or [],
            "advisor": r.advisor or "", "created_at": _iso(r.created_at), "updated_at": _iso(r.updated_at),
            "age": p.get("age"), "retirement_age": p.get("retirement_age"), "state": p.get("state"),
            "risk_tolerance": p.get("risk_tolerance"), "risk_profile": risk_name(p), "total_value": total,
            "n_holdings": len(p.get("current_portfolio") or []), "n_runs": n_runs, "last_run": last,
            "settings": getattr(r, "settings", None) or {},
            "profile_changed": bool(ran) and ran != persona_hash(p)}


_RISK_CACHE: Dict[str, Optional[str]] = {}


def risk_name(persona: Dict[str, Any]) -> Optional[str]:
    """The risk profile the client's questionnaire and situation lead to (the engine's own rule)."""
    key = json.dumps([persona.get(k) for k in ("risk_answers", "age", "retirement_age", "horizon_age",
                                               "annual_spending_real", "max_volatility", "risk_tolerance")],
                     default=str) + str(sum(float(h.get("value", 0) or 0) for h in persona.get("current_portfolio") or []))
    if key not in _RISK_CACHE:
        try:
            import copy as _copy
            from pipeline_trace import persona_from_dict
            from risk import apply_risk_profile
            _RISK_CACHE[key] = apply_risk_profile(persona_from_dict(_copy.deepcopy(persona))).name
        except Exception:  # noqa: BLE001
            _RISK_CACHE[key] = None
    return _RISK_CACHE[key]


def list_clients(query: str = "", status: str = "active", limit: int = 200, offset: int = 0) -> List[Dict[str, Any]]:
    q = select(clients).order_by(clients.c.updated_at.desc()).limit(min(limit, 1000)).offset(offset)
    if status in ("active", "archived"):
        q = q.where(clients.c.status == status)
    if query:
        q = q.where(func.lower(clients.c.name).contains(query.lower().strip()))
    with engine().connect() as c:
        rows = list(c.execute(q))
        ids = [r.id for r in rows]
        counts: Dict[str, int] = {}
        last: Dict[str, Dict[str, Any]] = {}
        if ids:
            for cid, n in c.execute(select(runs.c.client_id, func.count()).where(runs.c.client_id.in_(ids))
                                    .group_by(runs.c.client_id)):
                counts[cid] = n
            q2 = (select(runs.c.id, runs.c.client_id, runs.c.status, runs.c.summary, runs.c.created_at, runs.c.settings)
                  .where(runs.c.client_id.in_(ids)).order_by(runs.c.created_at.desc()))
            for r in c.execute(q2):
                if r.client_id not in last:
                    last[r.client_id] = {"id": r.id, "status": r.status, "summary": r.summary,
                                         "created_at": _iso(r.created_at),
                                         "settings": {"persona_hash": (r.settings or {}).get("persona_hash")}}
    pend = pending_counts(ids)
    out = [_client_row(r, last.get(r.id), counts.get(r.id, 0)) for r in rows]
    for o in out:
        o["pending_actions"] = pend.get(o["id"], 0)
    return out


def get_client(client_id: str) -> Optional[Dict[str, Any]]:
    with engine().connect() as c:
        r = c.execute(select(clients).where(clients.c.id == client_id)).first()
        if r is None:
            return None
        n = c.execute(select(func.count()).select_from(runs).where(runs.c.client_id == client_id)).scalar() or 0
    out = _client_row(r, None, n)
    out.update(persona=r.persona, policy=r.policy, products=r.products or [])
    return out


def pending_counts(ids: List[str]) -> Dict[str, int]:
    if not ids:
        return {}
    with engine().connect() as c:
        return {cid: n for cid, n in c.execute(select(actions.c.client_id, func.count())
                                                 .where(actions.c.client_id.in_(ids), actions.c.status == "pending")
                                                 .group_by(actions.c.client_id))}


def create_client(name: str, persona: Dict[str, Any], policy: Optional[Dict[str, Any]] = None, notes: str = "",
                  tags: Optional[List[str]] = None, advisor: str = "", actor: str = "advisor",
                  client_id: Optional[str] = None, products: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    name = (name or persona.get("name") or "").strip()
    if not name:
        raise ValueError("A client needs a name.")
    persona = {**persona, "name": name}
    cid = client_id or new_id()
    t = now()
    with engine().begin() as c:
        c.execute(insert(clients).values(id=cid, name=name[:200], persona=persona, policy=policy, products=products or [], notes=notes or "",
                                         tags=tags or [], advisor=advisor or "", status="active", created_at=t,
                                         updated_at=t))
    audit(actor, "client.create", cid, detail={"name": name})
    return get_client(cid)


def update_client(client_id: str, patch: Dict[str, Any], actor: str = "advisor") -> Dict[str, Any]:
    """patch: any of name, persona (whole), persona_patch (fields merged into the persona), policy, notes, tags,
    advisor, status."""
    cur = get_client(client_id)
    if cur is None:
        raise KeyError(client_id)
    vals: Dict[str, Any] = {}
    persona = dict(cur["persona"])
    if "persona" in patch and patch["persona"] is not None:
        persona = dict(patch["persona"])
    if patch.get("persona_patch"):
        persona.update(patch["persona_patch"])
    if persona != cur["persona"]:
        vals["persona"] = persona
    if patch.get("name"):
        vals["name"] = str(patch["name"]).strip()[:200]
        persona["name"] = vals["name"]
        vals["persona"] = persona
    elif persona.get("name") and persona["name"] != cur["name"]:
        vals["name"] = str(persona["name"]).strip()[:200]
    for k in ("policy", "notes", "tags", "advisor", "products", "settings"):
        if k in patch:
            vals[k] = patch[k]
    if "status" in patch:
        if patch["status"] not in ("active", "archived"):
            raise ValueError("status must be active or archived")
        vals["status"] = patch["status"]
    if not vals:
        return cur
    vals["updated_at"] = now()
    with engine().begin() as c:
        c.execute(update(clients).where(clients.c.id == client_id).values(**vals))
    changed = sorted(k for k in vals if k != "updated_at")
    if "persona" in vals:
        changed += sorted(k for k in set(persona) | set(cur["persona"])
                          if persona.get(k) != cur["persona"].get(k) and k != "name")
    audit(actor, "client.update", client_id, detail={"changed": changed[:40]})
    return get_client(client_id)


def delete_client(client_id: str, actor: str = "advisor") -> bool:
    """Deletes the client; its runs are kept but no longer linked (client_id NULL) unless deleted separately."""
    with engine().begin() as c:
        n = c.execute(delete(clients).where(clients.c.id == client_id)).rowcount
        c.execute(update(runs).where(runs.c.client_id == client_id).values(client_id=None))
    if n:
        audit(actor, "client.delete", None, detail={"client_id": client_id})
    return bool(n)


def seed_clients(personas: Iterable[tuple]) -> int:
    """First start: add the sample personas (persona, extra products) as clients so the book is not empty."""
    with engine().connect() as c:
        if c.execute(select(func.count()).select_from(clients)).scalar():
            return 0
    n = 0
    for p, extra in personas:
        p = {k: v for k, v in p.items() if not k.startswith("_")}
        create_client(p.get("name") or f"Sample client {n + 1}", p, tags=["sample"], actor="system",
                      products=extra or [])
        n += 1
    return n


# ---------------------------------------------------------------- runs

def _annual(e: Dict[str, Any]) -> Optional[float]:
    """Annualised (compound) return in the typical future; runs made before it was computed give the average."""
    a = e.get("annualised_return") or {}
    return a.get("median", e.get("expected_net_return"))


def summarize_trace(tr: Dict[str, Any]) -> Dict[str, Any]:
    """The few numbers a run list shows."""
    try:
        rec = tr["recommendation"]
        best, ci = rec["best_id"], rec["ci_id"]
        eng = tr["engine"]
        v = (tr.get("evaluator") or {}).get("verdict") or {}
        label = next((c.get("label") for c in tr["optimizer"]["candidates"] if c.get("id") == best), best)
        ces = v.get("ces") or {}
        gain = (v.get("ces_gain_vs_ci") / ces[ci]) if ces.get(ci) and v.get("ces_gain_vs_ci") is not None else None
        return {"verdict": v.get("verdict"), "scope": v.get("scope"), "keep_current": rec.get("keep_current"),
                "best_id": best, "best_label": label, "success": eng[best].get("success_probability"),
                "success_current": eng[ci].get("success_probability"), "ce_gain": gain,
                "return": _annual(eng[best]), "return_current": _annual(eng[ci]),
                "switching_cost": (eng[best].get("switch") or {}).get("total"),
                "n_paths": (tr.get("meta") or {}).get("n_paths"),
                "n_plans": len(tr["optimizer"]["candidates"]),
                "total_value": (tr.get("inputs") or {}).get("total_value"),
                "risk_profile": ((tr.get("inputs") or {}).get("risk_profile") or {}).get("name"),
                "client_name": ((tr.get("inputs") or {}).get("persona") or {}).get("name")}
    except Exception as e:  # noqa: BLE001
        return {"error": f"summary unavailable: {type(e).__name__}"}


def create_run(run_id: str, request: Dict[str, Any], client_id: Optional[str] = None, source: str = "ui",
               label: str = "") -> None:
    settings = {k: request.get(k) for k in ("n_paths", "mix_method", "n_mixes", "scenario", "seed", "step3",
                                            "evaluator") if k in request}
    settings["policy_enabled"] = not (isinstance(request.get("policy"), dict)
                                      and request["policy"].get("enabled") is False)
    settings["persona_hash"] = persona_hash(request.get("persona"))
    if client_id and get_client(client_id) is None:
        client_id = None
    with engine().begin() as c:
        c.execute(insert(runs).values(id=run_id, client_id=client_id, status="queued", source=source,
                                      label=label or "", settings=settings, request=_gz(request), created_at=now()))
    audit("assistant" if source == "assistant" else "advisor", "run.start", client_id, run_id,
          {"n_paths": settings.get("n_paths")})


def run_started(run_id: str) -> None:
    with engine().begin() as c:
        c.execute(update(runs).where(runs.c.id == run_id).values(status="running", started_at=now()))


_LAST_PROGRESS: Dict[str, float] = {}


def run_progress(run_id: str, progress: Dict[str, Any], every_s: float = 2.0) -> None:
    t = time.time()
    if t - _LAST_PROGRESS.get(run_id, 0) < every_s:
        return
    _LAST_PROGRESS[run_id] = t
    try:
        with engine().begin() as c:
            c.execute(update(runs).where(runs.c.id == run_id).values(progress=progress))
    except Exception:  # noqa: BLE001  progress is best effort
        pass


def run_done(run_id: str, trace: Dict[str, Any], seconds: float) -> None:
    _LAST_PROGRESS.pop(run_id, None)
    with engine().begin() as c:
        c.execute(update(runs).where(runs.c.id == run_id).values(
            status="done", trace=_gz(trace), summary=summarize_trace(trace), finished_at=now(),
            seconds=int(round(seconds)), progress=None))
        cid = c.execute(select(runs.c.client_id).where(runs.c.id == run_id)).scalar()
        if cid:
            c.execute(update(clients).where(clients.c.id == cid).values(updated_at=now()))


def run_failed(run_id: str, error: str, status: str = "error") -> None:
    _LAST_PROGRESS.pop(run_id, None)
    with engine().begin() as c:
        c.execute(update(runs).where(runs.c.id == run_id).values(status=status, error=error[:4000],
                                                                 finished_at=now()))


def mark_interrupted(older_than: datetime) -> int:
    """At engine start: runs this engine was running when it stopped can never finish."""
    with engine().begin() as c:
        return c.execute(update(runs).where(runs.c.status.in_(("queued", "running")),
                                            runs.c.created_at < older_than)
                         .values(status="interrupted", finished_at=now(),
                                 error="The engine restarted while this analysis was running. Run it again.")).rowcount


_RUN_COLS = [runs.c.id, runs.c.client_id, runs.c.status, runs.c.source, runs.c.label, runs.c.note, runs.c.starred,
             runs.c.settings, runs.c.progress, runs.c.summary, runs.c.error, runs.c.created_at, runs.c.started_at,
             runs.c.finished_at, runs.c.seconds]


def _run_row(r) -> Dict[str, Any]:
    d = dict(r._mapping)
    for k in ("created_at", "started_at", "finished_at"):
        d[k] = _iso(d.get(k))
    d["starred"] = bool(d.get("starred"))
    return d


def _runs_filter(q, client_id: Optional[str], status: Optional[str]):
    if client_id:
        q = q.where(runs.c.client_id == client_id)
    if status:
        q = q.where(runs.c.status == status)
    return q


def list_runs(client_id: Optional[str] = None, limit: int = 50, status: Optional[str] = None,
              offset: int = 0) -> List[Dict[str, Any]]:
    q = select(*_RUN_COLS, clients.c.name.label("client_name")).select_from(
        runs.outerjoin(clients, clients.c.id == runs.c.client_id))
    q = _runs_filter(q, client_id, status).order_by(runs.c.created_at.desc()).limit(max(1, min(limit, 500))).offset(max(0, offset))
    with engine().connect() as c:
        return [_run_row(r) for r in c.execute(q)]


def count_runs(client_id: Optional[str] = None, status: Optional[str] = None) -> int:
    with engine().connect() as c:
        return int(c.execute(_runs_filter(select(func.count()).select_from(runs), client_id, status)).scalar() or 0)


def backfill_summaries(limit: int = 500) -> int:
    """Finished runs saved before a summary field existed (the yearly return) get their summary recomputed from the
    stored trace, so the client book shows it without re-running. Returns how many were updated."""
    with engine().connect() as c:
        rows = c.execute(select(runs.c.id, runs.c.summary).where(runs.c.status == "done")
                         .order_by(runs.c.created_at.desc()).limit(limit)).all()
    n = 0
    for rid, summ in rows:
        if isinstance(summ, dict) and "return" in summ:
            continue
        with engine().connect() as c:
            blob = c.execute(select(runs.c.trace).where(runs.c.id == rid)).scalar()
        tr = _ungz(blob) if blob is not None else None
        if not isinstance(tr, dict):
            continue
        new = summarize_trace(tr)
        if not new or "return" not in new:
            continue
        with engine().begin() as c:
            c.execute(update(runs).where(runs.c.id == rid).values(summary=new))
        n += 1
    return n


def get_run(run_id: str, with_trace: bool = False, with_request: bool = False) -> Optional[Dict[str, Any]]:
    cols = list(_RUN_COLS) + ([runs.c.trace] if with_trace else []) + ([runs.c.request] if with_request else [])
    with engine().connect() as c:
        r = c.execute(select(*cols).where(runs.c.id == run_id)).first()
    if r is None:
        return None
    d = _run_row(r)
    if with_trace:
        d["trace"] = _ungz(d.get("trace"))
    if with_request:
        d["request"] = _ungz(d.get("request"))
    return d


def patch_run(run_id: str, patch: Dict[str, Any], actor: str = "advisor") -> Optional[Dict[str, Any]]:
    vals = {k: patch[k] for k in ("label", "note") if k in patch}
    if "starred" in patch:
        vals["starred"] = 1 if patch["starred"] else 0
    if "client_id" in patch:
        vals["client_id"] = patch["client_id"] or None
    if vals:
        with engine().begin() as c:
            c.execute(update(runs).where(runs.c.id == run_id).values(**vals))
        audit(actor, "run.update", vals.get("client_id"), run_id, {"changed": sorted(vals)})
    return get_run(run_id)


def delete_run(run_id: str, actor: str = "advisor") -> bool:
    with engine().begin() as c:
        cid = c.execute(select(runs.c.client_id).where(runs.c.id == run_id)).scalar()
        n = c.execute(delete(runs).where(runs.c.id == run_id)).rowcount
    if n:
        audit(actor, "run.delete", cid, run_id)
    return bool(n)


# ---------------------------------------------------------------- AI results

def save_ai(run_id: str, task: str, args: Dict[str, Any], status: str, result: Any = None, error: str = "",
            ai_id: Optional[str] = None) -> str:
    aid = ai_id or new_id(16)
    try:
        with engine().begin() as c:
            if c.execute(select(runs.c.id).where(runs.c.id == run_id)).first() is None:
                return aid
            exists = c.execute(select(ai_results.c.id).where(ai_results.c.id == aid)).first()
            vals = dict(status=status, result=result, error=error or None,
                        finished_at=now() if status in ("done", "error") else None)
            if exists:
                c.execute(update(ai_results).where(ai_results.c.id == aid).values(**vals))
            else:
                c.execute(insert(ai_results).values(id=aid, run_id=run_id, task=task, args=args or {},
                                                    created_at=now(), **vals))
    except Exception:  # noqa: BLE001  the AI result still reaches the page that asked
        pass
    return aid


def list_ai(run_id: str) -> List[Dict[str, Any]]:
    with engine().connect() as c:
        rows = c.execute(select(ai_results).where(ai_results.c.run_id == run_id)
                         .order_by(ai_results.c.created_at.desc()))
        return [{**dict(r._mapping), "created_at": _iso(r.created_at), "finished_at": _iso(r.finished_at)}
                for r in rows]


# ---------------------------------------------------------------- assistant sessions and run events

def session_load(sid: str) -> Optional[Dict[str, Any]]:
    with engine().connect() as c:
        r = c.execute(select(agent_sessions.c.data).where(agent_sessions.c.id == sid)).first()
    return r.data if r else None


def session_save(sess: Dict[str, Any]) -> None:
    vals = dict(kind=sess.get("kind", "catalogue"), title=(sess.get("title") or "")[:200], data=sess,
                updated_at=now())
    with engine().begin() as c:
        if c.execute(select(agent_sessions.c.id).where(agent_sessions.c.id == sess["id"])).first():
            c.execute(update(agent_sessions).where(agent_sessions.c.id == sess["id"]).values(**vals))
        else:
            c.execute(insert(agent_sessions).values(id=sess["id"], **vals))


def session_list(kind: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
    q = select(agent_sessions.c.data).order_by(agent_sessions.c.updated_at.desc()).limit(limit)
    if kind:
        q = q.where(agent_sessions.c.kind == kind)
    with engine().connect() as c:
        return [r.data for r in c.execute(q)]


def session_delete(sid: str) -> bool:
    with engine().begin() as c:
        return bool(c.execute(delete(agent_sessions).where(agent_sessions.c.id == sid)).rowcount)


_SEQ: Dict[str, int] = {}
_SEQ_LOCK = threading.Lock()


def event_append(run_id: str, ev: Dict[str, Any]) -> None:
    with _SEQ_LOCK:
        if run_id not in _SEQ:
            with engine().connect() as c:
                _SEQ[run_id] = c.execute(select(func.count()).select_from(agent_events)
                                         .where(agent_events.c.run_id == run_id)).scalar() or 0
        seq = _SEQ[run_id]
        _SEQ[run_id] = seq + 1
    with engine().begin() as c:
        c.execute(insert(agent_events).values(run_id=run_id, seq=seq, event=json.loads(json.dumps(ev, default=str))))
    if ev.get("type") in ("final", "error"):
        _SEQ.pop(run_id, None)


def event_read(run_id: str, after: int = 0) -> List[Dict[str, Any]]:
    with engine().connect() as c:
        rows = list(c.execute(select(agent_events.c.event).where(agent_events.c.run_id == run_id,
                                                                 agent_events.c.seq >= after)
                              .order_by(agent_events.c.seq)))
    return [r.event for r in rows]


def event_exists(run_id: str) -> bool:
    with engine().connect() as c:
        return c.execute(select(agent_events.c.id).where(agent_events.c.run_id == run_id).limit(1)).first() is not None


def event_runs(limit: int = 30) -> List[str]:
    with engine().connect() as c:
        rows = c.execute(select(agent_events.c.run_id, func.max(agent_events.c.id).label("m"))
                         .group_by(agent_events.c.run_id).order_by(func.max(agent_events.c.id).desc()).limit(limit))
        return [r.run_id for r in rows]


# ---------------------------------------------------------------- attachments

def save_attachment(name: str, kind: str, mime: str, size: int, text: str, note: str = "",
                    preview: Optional[bytes] = None, client_id: Optional[str] = None) -> Dict[str, Any]:
    aid = new_id(16)
    if client_id and get_client(client_id) is None:
        client_id = None
    with engine().begin() as c:
        c.execute(insert(attachments).values(id=aid, name=name[:300], kind=kind, mime=mime[:120], size=size,
                                             text=text, note=note, preview=preview, client_id=client_id,
                                             created_at=now()))
    if client_id:
        audit("advisor", "document.add", client_id, detail={"attachment": aid, "name": name[:200]})
    return {"id": aid, "name": name, "kind": kind, "size": size, "chars": len(text or ""), "note": note,
            "has_preview": preview is not None, "client_id": client_id}


def get_attachment(aid: str, with_preview: bool = False) -> Optional[Dict[str, Any]]:
    cols = [attachments.c.id, attachments.c.name, attachments.c.kind, attachments.c.mime, attachments.c.size,
            attachments.c.text, attachments.c.note] + ([attachments.c.preview] if with_preview else [])
    with engine().connect() as c:
        r = c.execute(select(*cols).where(attachments.c.id == aid)).first()
    return dict(r._mapping) if r else None


def link_attachment(aid: str, client_id: Optional[str]) -> None:
    if not client_id:
        return
    with engine().begin() as c:
        c.execute(update(attachments).where(attachments.c.id == aid, attachments.c.client_id.is_(None))
                  .values(client_id=client_id))


def list_documents(client_id: str, limit: int = 100) -> List[Dict[str, Any]]:
    cols = [attachments.c.id, attachments.c.name, attachments.c.kind, attachments.c.mime, attachments.c.size,
            attachments.c.note, attachments.c.created_at, func.length(attachments.c.text).label("chars"),
            (attachments.c.preview.isnot(None)).label("has_preview")]
    with engine().connect() as c:
        rows = c.execute(select(*cols).where(attachments.c.client_id == client_id)
                         .order_by(attachments.c.created_at.desc()).limit(limit))
        return [{**dict(r._mapping), "has_preview": bool(r.has_preview), "created_at": _iso(r.created_at)}
                for r in rows]


def unlink_document(client_id: str, aid: str) -> bool:
    with engine().begin() as c:
        n = c.execute(update(attachments).where(attachments.c.id == aid, attachments.c.client_id == client_id)
                      .values(client_id=None)).rowcount
    if n:
        audit("advisor", "document.remove", client_id, detail={"attachment": aid})
    return bool(n)


# ---------------------------------------------------------------- AI work and scenarios for a client

def client_ai(client_id: str, tasks: Optional[List[str]] = None, limit: int = 100) -> List[Dict[str, Any]]:
    """AI results (explanations, reviews, what-ifs, answers, compliance) on any of the client's analyses."""
    q = (select(ai_results, runs.c.created_at.label("run_created")).join(runs, runs.c.id == ai_results.c.run_id)
         .where(runs.c.client_id == client_id).order_by(ai_results.c.created_at.desc()).limit(limit))
    if tasks:
        q = q.where(ai_results.c.task.in_(tasks))
    with engine().connect() as c:
        return [{**{k: v for k, v in dict(r._mapping).items() if k != "run_created"},
                 "created_at": _iso(r.created_at), "finished_at": _iso(r.finished_at),
                 "run_created": _iso(r.run_created)} for r in c.execute(q)]


def delete_ai(ai_id: str, client_id: Optional[str] = None) -> bool:
    with engine().begin() as c:
        n = c.execute(delete(ai_results).where(ai_results.c.id == ai_id)).rowcount
    if n:
        audit("advisor", "ai.delete", client_id, detail={"ai_result": ai_id})
    return bool(n)


# ---------------------------------------------------------------- proposed actions (approve before they happen)

def _action_row(r) -> Dict[str, Any]:
    d = dict(r._mapping)
    d["created_at"], d["decided_at"] = _iso(r.created_at), _iso(r.decided_at)
    return d


def action_create(kind: str, args: Dict[str, Any], title: str, detail: Any = None, client_id: Optional[str] = None,
                  run_id: Optional[str] = None, session_id: Optional[str] = None,
                  agent_run: Optional[str] = None) -> Dict[str, Any]:
    aid = new_id(16)
    with engine().begin() as c:
        c.execute(insert(actions).values(id=aid, client_id=client_id, run_id=run_id, session_id=session_id,
                                         agent_run=agent_run, kind=kind, args=json.loads(json.dumps(args, default=str)),
                                         title=title[:300], detail=json.loads(json.dumps(detail, default=str)),
                                         status="pending", created_at=now()))
    audit("assistant", "action.propose", client_id, run_id, {"action": aid, "kind": kind, "title": title[:200]})
    return action_get(aid)


def action_get(aid: str) -> Optional[Dict[str, Any]]:
    with engine().connect() as c:
        r = c.execute(select(actions).where(actions.c.id == aid)).first()
    return _action_row(r) if r else None


def action_list(client_id: Optional[str] = None, status: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    q = select(actions).order_by(actions.c.created_at.desc()).limit(limit)
    if client_id:
        q = q.where(actions.c.client_id == client_id)
    if status:
        q = q.where(actions.c.status == status)
    with engine().connect() as c:
        return [_action_row(r) for r in c.execute(q)]


def action_decide(aid: str, status: str, result: Any = None, error: str = "", actor: str = "advisor") -> Dict[str, Any]:
    with engine().begin() as c:
        n = c.execute(update(actions).where(actions.c.id == aid, actions.c.status == "pending")
                      .values(status=status, result=json.loads(json.dumps(result, default=str)), error=error or None,
                              decided_at=now())).rowcount
    a = action_get(aid)
    if n and a:
        audit(actor, f"action.{status}", a.get("client_id"), a.get("run_id"),
              {"action": aid, "kind": a["kind"], "title": a["title"][:200], "error": (error or "")[:200] or None})
    return a


def sessions_for_client(client_id: str, limit: int = 30) -> List[Dict[str, Any]]:
    out = []
    for s in session_list("copilot", 300):
        if client_id in (s.get("client_ids") or []):
            out.append({"id": s["id"], "title": s.get("title"), "updated": s.get("updated"),
                        "turns": len(s.get("turns") or [])})
        if len(out) >= limit:
            break
    return out
