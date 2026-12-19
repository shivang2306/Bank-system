"""Per-account mutexes (in-process).

A dict of threading.Lock keyed by account_id. A global lock guards creation so
two threads asking for the same new account cannot each create their own Lock.

These locks only work inside ONE process, which is why uvicorn runs with a
single worker. The database row locks in transfer_money() are the real safety
net; the mutex is an extra application-level layer.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Iterator

from .config import settings
from .errors import ApiError

_locks: dict[int, threading.Lock] = {}
_registry_guard = threading.Lock()


def _lock_for(account_id: int) -> threading.Lock:
    with _registry_guard:
        lock = _locks.get(account_id)
        if lock is None:
            lock = _locks[account_id] = threading.Lock()
        return lock


@contextmanager
def account_locks(account_a: int, account_b: int) -> Iterator[None]:
    """Hold the locks of BOTH accounts for the duration of the block.

    Deadlock prevention: every caller acquires in ASCENDING account_id order.
    Without that rule, transfer A->B (locks A then B) and B->A (locks B then A)
    could each hold one lock and wait forever for the other. With a single
    global order, the thread that holds the lower id can always get the higher
    one eventually, so a circular wait cannot form.

    Locks are released in a finally block, so an exception inside the critical
    section never leaves an account locked. set() handles A == B (a
    non-reentrant Lock must not be taken twice by the same thread).
    """
    ordered = sorted({account_a, account_b})
    acquired: list[threading.Lock] = []
    try:
        for account_id in ordered:
            lock = _lock_for(account_id)
            # A timeout keeps a stuck holder from hanging every request forever.
            if not lock.acquire(timeout=settings.lock_timeout_s):
                raise ApiError(503, "lock_timeout", "Account is busy, try again")
            acquired.append(lock)
        yield
    finally:
        for lock in reversed(acquired):
            lock.release()
