"""Each analysis runs in its own process.

The engine solves in parallel with fork()-ed workers. Forking from the web server, which always has other threads
busy (requests, the AI layer, database calls), can copy a lock that another thread holds at that instant; the
worker then waits on it for ever and the analysis hangs. So every analysis is started in a fresh, spawned interpreter
whose only thread is the analysis: its forks are safe, it does not inherit the server's listening socket, and if it
stops making progress it is killed (with its own workers) and the run is marked failed instead of hanging.

The child sends ("progress", dict), then ("done", trace) or ("error", (message, http_status)) over a pipe.
"""
from __future__ import annotations

import os
import signal
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict

ROOT = Path(__file__).resolve().parent.parent
STALL_S = float(os.environ.get("MOMO_RUN_STALL_S", "1200"))  # no progress for this long: the run is stopped
MAX_S = float(os.environ.get("MOMO_RUN_MAX_S", "7200"))


def _child(payload: Dict[str, Any], conn) -> None:
    os.setpgrp()  # its solver workers join this group, so stopping the run stops them too
    for p in (ROOT / "src", ROOT):
        if str(p) not in sys.path:
            sys.path.insert(0, str(p))
    try:
        from fastapi import HTTPException
        import pipeline_trace as pt
        from api.server import RunRequest, run
        pt.PROGRESS = lambda p: conn.send(("progress", p))
        try:
            conn.send(("done", run(RunRequest.model_validate(payload))))
        except HTTPException as e:
            conn.send(("error", (str(e.detail), e.status_code)))
    except Exception as e:  # noqa: BLE001
        conn.send(("error", (f"{type(e).__name__}: {e}", 500)))
    finally:
        conn.close()


class RunFailed(Exception):
    def __init__(self, message: str, code: int = 500):
        super().__init__(message)
        self.code = code


def run_isolated(payload: Dict[str, Any], on_progress: Callable[[Dict[str, Any]], None]) -> Dict[str, Any]:
    """Run one analysis in a child process; returns the trace or raises RunFailed."""
    import multiprocessing as mp
    ctx = mp.get_context("spawn")
    parent, child = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_child, args=(payload, child), name="momo-analysis", daemon=False)
    proc.start()
    child.close()
    t0 = last = time.time()
    try:
        while True:
            if parent.poll(5):
                try:
                    kind, val = parent.recv()
                except EOFError:
                    raise RunFailed("The analysis process ended unexpectedly.")
                last = time.time()
                if kind == "progress":
                    on_progress(val)
                elif kind == "done":
                    return val
                else:
                    msg, code = val
                    raise RunFailed(msg, code)
            elif not proc.is_alive():
                raise RunFailed(f"The analysis process stopped (exit code {proc.exitcode}).")
            now = time.time()
            if now - last > STALL_S:
                raise RunFailed(f"The analysis made no progress for {int(STALL_S // 60)} minutes and was stopped.")
            if now - t0 > MAX_S:
                raise RunFailed(f"The analysis took longer than {int(MAX_S // 60)} minutes and was stopped.")
    finally:
        _stop(proc)
        parent.close()


def _stop(proc) -> None:
    proc.join(timeout=10)
    if proc.is_alive() or proc.exitcode is None:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            proc.kill()
        proc.join(timeout=10)
    else:  # normal end: make sure no solver worker of its group is left behind
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

