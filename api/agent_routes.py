"""Routes for the catalogue agent (src/agent). Included from api/server.py.

A message starts a background run (graph.start_run) and returns its run_id at once; the browser follows the run's
event log with /runs/{run_id}/stream, so closing or reloading the page never kills a run, and a reopened page
re-attaches. Sessions (full conversation context) and long-term memory persist on disk. The agent can only create
proposals; approving one here merges it into the catalogue after the duplicate and schema checks.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from agent import sessions, store  # noqa: E402

router = APIRouter(prefix="/api/agent", tags=["agent"])
TERMINAL = ("final", "error")


def _graph():
    from agent import graph  # lazy: LangChain/Ollama are optional
    return graph


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=8000)
    conversation_id: Optional[str] = Field(None, max_length=40)
    kind: Literal["catalogue", "copilot"] = "catalogue"   # the catalogue agent or the firm assistant
    attachments: List[str] = Field(default_factory=list, max_length=8)
    screen: Optional[Dict[str, Any]] = None              # what the advisor has open (client, run, page)


@router.get("/status")
def agent_status() -> Dict[str, Any]:
    try:
        return _graph().status()
    except ImportError as e:
        return {"ready": False, "reachable": False, "packages": False, "model": None, "error": f"Missing package: {e.name}"}


@router.post("/chat")
def chat(req: ChatRequest) -> Dict[str, Any]:
    """Start a run; returns {run_id, conversation_id}. Follow it with GET /runs/{run_id}/stream."""
    g = _graph()
    message, atts = req.message, []
    if req.attachments:
        from firm import store as fstore
        for aid in req.attachments:
            a = fstore.get_attachment(aid)
            if a:
                atts.append(a)
        if atts:
            message += "\n\n[Attachments: " + "; ".join(
                f"{a['id']} = {a['name']} ({a['kind']}, {len(a.get('text') or '')} chars of text"
                + (f"; {a['note']}" if a.get("note") else "") + ")" for a in atts) + ". Read them with read_attachment.]"
    client_id = None
    if req.kind == "copilot" and req.conversation_id:
        from firm import store as fstore
        decided = [a for a in fstore.action_list(None, None, 60)
                   if a.get("session_id") == req.conversation_id and a["status"] != "pending"][:6]
        if decided:
            message += ("\n\n[Your earlier proposals and what the advisor decided: " + "; ".join(
                f"{a['title']}: {a['status']}" + (f" ({a['error']})" if a.get("error") else "") for a in decided) + "]")
    if req.kind == "copilot" and req.screen:
        sc = {k: v for k, v in req.screen.items()
              if k in ("client_id", "client_name", "run_id", "page", "tab", "context") and v}
        client_id = sc.get("client_id")
        if client_id:
            from firm import store as fstore
            for a in atts:
                fstore.link_attachment(a["id"], client_id)
        if sc:
            message += ("\n\n[Context, not part of the request: the advisor has this open on screen: " + json.dumps(sc)
                        + ". It is the target only if the request says 'this client', 'this plan', 'current' or "
                        "names no client.]")
    try:
        return g.start_run(message, req.conversation_id, req.kind, atts, client_id=client_id)
    except g.AgentUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=429, detail=str(e))


@router.get("/runs/{run_id}/stream")
async def stream(run_id: str, after: int = 0):
    """Newline-delimited JSON: every event of the run from line `after`, then new ones as they are written, until
    the run ends (final / error). A run that is no longer running and has no ending (server restart) ends with an
    'interrupted' error event."""
    g = _graph()
    try:
        g.read_run(run_id, 0)
    except KeyError:
        raise HTTPException(status_code=404, detail="No such run")

    async def gen():
        n = max(0, after)
        idle = 0.0
        while True:
            evs = g.read_run(run_id, n)
            for e in evs:
                yield json.dumps({**e, "_i": n}, ensure_ascii=False, default=str) + "\n"
                n += 1
                if e.get("type") in TERMINAL:
                    return
            if evs:
                idle = 0.0
            elif not g.is_running(run_id):
                idle += 0.25
                if idle > 2.0:  # give the writer a moment, then declare it lost
                    yield json.dumps({"type": "error", "error": "This run was interrupted (the server restarted or "
                                      "the run crashed). Its work up to here is saved.", "_i": n}) + "\n"
                    return
            else:
                idle = 0.0
            await asyncio.sleep(0.25)

    return StreamingResponse(gen(), media_type="application/x-ndjson",
                             headers={"Content-Encoding": "identity", "X-Accel-Buffering": "no",
                                      "Cache-Control": "no-cache"})


@router.post("/runs/{run_id}/stop")
def stop(run_id: str) -> Dict[str, Any]:
    if not _graph().stop_run(run_id):
        raise HTTPException(status_code=404, detail="That run is not running")
    return {"stopping": run_id}


@router.get("/runs")
def runs(limit: int = 30) -> Dict[str, Any]:
    return {"runs": _graph().list_runs(min(max(1, limit), 200))}


@router.get("/runs/{run_id}")
def run_detail(run_id: str) -> Dict[str, Any]:
    try:
        return {"run_id": run_id, "events": _graph().read_run(run_id)}
    except KeyError:
        raise HTTPException(status_code=404, detail="No such run")


# ------------------------------------------------------------------ sessions

@router.get("/sessions")
def list_sessions(limit: int = 50, kind: str = "catalogue") -> Dict[str, Any]:
    return {"sessions": sessions.listing(min(max(1, limit), 200), kind if kind in ("catalogue", "copilot") else "catalogue")}


@router.get("/sessions/{sid}")
def get_session(sid: str) -> Dict[str, Any]:
    """The session's turns, each with its run's events (token events dropped: llm_end carries the full text)."""
    s = sessions.load(sid)
    if s is None:
        raise HTTPException(status_code=404, detail="No such session")
    g = _graph()
    turns = []
    for t in s.get("turns", []):
        try:
            evs = [e for e in g.read_run(t["run_id"]) if e.get("type") != "token"]
        except KeyError:
            evs = []
        running = g.is_running(t["run_id"])
        turns.append({**t, "events": evs, "running": running,
                      "n_lines": len(g.read_run(t["run_id"])) if running else None})
    return {"id": s["id"], "kind": s.get("kind", "catalogue"), "title": s.get("title"), "created": s.get("created"),
            "updated": s.get("updated"),
            "turns": turns, "active_run": g.active_run(sid), "context_messages": len(s.get("messages", []))}


@router.delete("/sessions/{sid}")
def delete_session(sid: str) -> Dict[str, Any]:
    if _graph().active_run(sid):
        raise HTTPException(status_code=409, detail="Stop the running run first")
    if not sessions.delete(sid):
        raise HTTPException(status_code=404, detail="No such session")
    return {"deleted": sid}


# ------------------------------------------------------------------ memory

class MemoryRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=400)


@router.get("/memory")
def get_memory() -> Dict[str, Any]:
    return {"memory": sessions.memory()}


@router.post("/memory")
def add_memory(req: MemoryRequest) -> Dict[str, Any]:
    try:
        return {"added": sessions.remember(req.text, by="user")}
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.delete("/memory/{mid}")
def delete_memory(mid: str) -> Dict[str, Any]:
    if not sessions.forget(mid):
        raise HTTPException(status_code=404, detail="No such memory")
    return {"deleted": mid}


# ------------------------------------------------------------------ proposals

@router.get("/proposals")
def proposals() -> Dict[str, Any]:
    return {"proposals": store.list_proposals()}


@router.post("/proposals/{proposal_id}/approve")
def approve(proposal_id: str) -> Dict[str, Any]:
    try:
        return store.approve(proposal_id, actor="user (api)")
    except KeyError:
        raise HTTPException(status_code=404, detail="No such pending proposal")
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.post("/proposals/{proposal_id}/reject")
def reject(proposal_id: str) -> Dict[str, Any]:
    try:
        return store.reject(proposal_id, actor="user (api)")
    except KeyError:
        raise HTTPException(status_code=404, detail="No such pending proposal")


@router.get("/log")
def log(limit: int = 50) -> Dict[str, Any]:
    return {"log": store.read_log(min(max(1, limit), 500))}


# ------------------------------------------------------------------ attachments (the assistant's file input)

MAX_UPLOAD = 15 * 1024 * 1024
TEXT_EXT = (".txt", ".md", ".csv", ".tsv", ".json", ".xml", ".html", ".htm")


def extract(name: str, mime: str, data: bytes) -> Dict[str, Any]:
    """Text the assistant can read from an uploaded file, plus a preview for images."""
    import io
    low = name.lower()
    if low.endswith(".pdf") or mime == "application/pdf":
        from pypdf import PdfReader
        r = PdfReader(io.BytesIO(data))
        text = "\n".join((p.extract_text() or "") for p in r.pages[:40])
        note = "" if text.strip() else "a scanned PDF with no text layer: its text cannot be read here"
        return {"kind": "pdf", "text": text, "note": note + (f"; first 40 of {len(r.pages)} pages" if len(r.pages) > 40 else "")}
    if low.endswith((".xlsx", ".xlsm", ".xls")):
        import pandas as pd
        sheets = pd.read_excel(io.BytesIO(data), sheet_name=None)
        parts = [f"# sheet {k}\n" + v.head(500).to_csv(index=False) for k, v in sheets.items()]
        return {"kind": "sheet", "text": "\n".join(parts)[:60000], "note": ""}
    if low.endswith(TEXT_EXT) or mime.startswith("text/") or mime == "application/json":
        return {"kind": "text", "text": data.decode("utf-8", errors="replace")[:60000], "note": ""}
    if mime.startswith("image/") or low.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif")):
        from PIL import Image
        im = Image.open(io.BytesIO(data))
        im.thumbnail((640, 640))
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "JPEG", quality=80)
        text, note = "", ""
        try:
            import pytesseract  # optional: text from screenshots and scanned statements
            text = pytesseract.image_to_string(Image.open(io.BytesIO(data)))
        except Exception:  # noqa: BLE001
            note = ("an image: no text reader (OCR) or vision model is installed on the server, so its contents "
                    "cannot be read; ask the advisor to type the key numbers or upload a PDF/CSV")
        return {"kind": "image", "text": text, "note": note, "preview": buf.getvalue()}
    if low.endswith(".docx"):
        try:
            import docx  # python-docx, optional
            d = docx.Document(io.BytesIO(data))
            return {"kind": "text", "text": "\n".join(p.text for p in d.paragraphs)[:60000], "note": ""}
        except ImportError:
            pass
    raise HTTPException(status_code=415, detail=f"Cannot read {name}: use PDF, Excel, CSV, text or an image.")


@router.post("/attachments")
async def upload(file: UploadFile = File(...), client_id: Optional[str] = None) -> Dict[str, Any]:
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(status_code=413, detail="Files up to 15 MB.")
    name = (file.filename or "file")[:300]
    mime = file.content_type or ""
    try:
        x = extract(name, mime, data)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=422, detail=f"Could not read {name}: {type(e).__name__}: {str(e)[:200]}")
    from firm import store as fstore
    return fstore.save_attachment(name, x["kind"], mime, len(data), x.get("text") or "", x.get("note") or "",
                                  x.get("preview"), client_id=client_id)


@router.get("/attachments/{aid}/preview")
def attachment_preview(aid: str):
    from firm import store as fstore
    a = fstore.get_attachment(aid, with_preview=True)
    if not a or not a.get("preview"):
        raise HTTPException(status_code=404, detail="No preview")
    return Response(content=a["preview"], media_type="image/jpeg", headers={"Cache-Control": "max-age=86400"})
