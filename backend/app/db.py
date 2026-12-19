"""Connection pool and a helper to borrow a connection.

get_connection() commits when the block exits normally and rolls back if it
raises. transfer_money logs FAILED rows inside the caller's transaction, so
callers must NOT raise inside the block for a failed transfer, or the FAILED
row would be rolled back with it. Return first, raise after the block.
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

from .config import settings

logger = logging.getLogger("bank.db")

_pool: ConnectionPool | None = None


def open_pool() -> None:
    global _pool
    if _pool is not None:
        return
    _pool = ConnectionPool(
        conninfo=settings.database_url,
        min_size=settings.db_pool_min_size,
        max_size=settings.db_pool_max_size,
        kwargs={
            "row_factory": dict_row,
            "options": "-c timezone=UTC",
        },
        open=False,
    )
    # Do not crash if the database is slow to come up: keep retrying in the
    # background and let /api/health report the state.
    _pool.open(wait=False)
    try:
        _pool.wait(timeout=settings.db_pool_timeout)
        logger.info("Database pool ready")
    except PoolTimeout:
        logger.warning("Database not reachable yet; the pool will keep retrying")


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def get_connection() -> Iterator[psycopg.Connection]:
    if _pool is None:
        raise PoolTimeout("Connection pool is not open")
    with _pool.connection(timeout=settings.db_pool_timeout) as conn:
        yield conn


def ping() -> bool:
    try:
        with get_connection() as conn:
            conn.execute("SELECT 1")
        return True
    except Exception:  # noqa: BLE001 - health check reports, never raises
        return False
