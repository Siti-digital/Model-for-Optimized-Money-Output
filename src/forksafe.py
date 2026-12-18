"""Forking worker pools safely inside a threaded server.

The engine solves in parallel with fork()-ed worker processes (the problem closures cannot be pickled). A fork copies
only the forking thread; any lock another thread held at that instant stays locked for ever in the child. With the
firm database, request threads talk to Postgres over TLS while an analysis runs, so a fork landing in the middle of
such a call left a worker blocked on a futex and the analysis hung at "Building candidate portfolios".

Two rules fix it:
- database calls hold a shared lock (`db_call`), and creating a pool holds it exclusively (`fork_pool`): no thread is
  inside libpq/OpenSSL when the workers are forked; other database calls simply wait the few milliseconds it takes;
- the garbage collector is frozen across the fork, so a child never finalizes an inherited connection object.
"""
from __future__ import annotations

import contextlib
import gc
import multiprocessing as mp
import threading
from typing import Iterator


class _RW:
    """Many readers (database calls) or one writer (a fork)."""

    def __init__(self) -> None:
        self._c = threading.Condition(threading.Lock())
        self._readers = 0
        self._writer = False
        self._waiting = 0  # forks waiting: new database calls queue behind them, so a fork is never starved
        self._owner: dict = {}  # thread id -> read depth, so nested database calls do not deadlock

    @contextlib.contextmanager
    def read(self) -> Iterator[None]:
        tid = threading.get_ident()
        with self._c:
            if not self._owner.get(tid):
                while self._writer or self._waiting:
                    self._c.wait()
                self._readers += 1
            self._owner[tid] = self._owner.get(tid, 0) + 1
        try:
            yield
        finally:
            with self._c:
                self._owner[tid] -= 1
                if not self._owner[tid]:
                    del self._owner[tid]
                    self._readers -= 1
                    self._c.notify_all()

    @contextlib.contextmanager
    def write(self) -> Iterator[None]:
        tid = threading.get_ident()
        mine = self._owner.get(tid, 0)  # a thread forking from inside a database call cannot wait for itself
        with self._c:
            self._waiting += 1
            try:
                while self._writer or self._readers > (1 if mine else 0):
                    self._c.wait()
            finally:
                self._waiting -= 1
            self._writer = True
        try:
            yield
        finally:
            with self._c:
                self._writer = False
                self._c.notify_all()


GUARD = _RW()


def db_call():
    """Context manager around any database (network) call."""
    return GUARD.read()


def fork_pool(processes: int):
    """A fork-context multiprocessing Pool created while no other thread is inside a database call."""
    with GUARD.write():
        frozen = gc.isenabled()
        gc.disable()
        gc.freeze()
        try:
            return mp.get_context("fork").Pool(processes)
        finally:
            gc.unfreeze()
            if frozen:
                gc.enable()
