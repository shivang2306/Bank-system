"""FastAPI app: /api routers, clean JSON errors, static frontend mounted last."""
from __future__ import annotations
import logging
import mimetypes
from contextlib import asynccontextmanager
from pathlib import Path

import psycopg

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg_pool import PoolTimeout
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import auth, db
from .config import settings
from .errors import ApiError
from .routers import accounts, admin, customers, simulation, transfers

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("bank")


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.open_pool()
    try:
        with db.get_connection() as conn:
            auth.ensure_auth_schema(conn)
        yield
    finally:
        db.close_pool()


app = FastAPI(title="Bank Transfer System", version="0.5.0", lifespan=lifespan)


# ---- routers (everything under /api) --------------------------------------
@app.get("/api/health", tags=["health"])
def health():
    if db.ping():
        return {"status": "ok", "database": "up"}
    return JSONResponse(status_code=503, content={"status": "degraded", "database": "down"})


for module in (auth, admin, customers, accounts, transfers, simulation):
    app.include_router(module.router, prefix="/api")


# ---- error handlers --------------------------------------------------------
def _error(status: int, code: str, message: str, **extra) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": {"code": code, "message": message, **extra}})


_CONSTRAINT_MESSAGES = {
    "uq_customers_email": "A customer with this email already exists",
    "uq_accounts_account_number": "An account with this number already exists",
}


@app.exception_handler(ApiError)
async def api_error_handler(_: Request, exc: ApiError):
    return JSONResponse(status_code=exc.status_code, content=exc.body())


@app.exception_handler(RequestValidationError)
async def validation_handler(_: Request, exc: RequestValidationError):
    details = [
        {"field": ".".join(str(p) for p in e["loc"] if p != "body"), "message": e["msg"]}
        for e in exc.errors()
    ]
    return _error(422, "validation_error", "Request validation failed", details=details)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(_: Request, exc: StarletteHTTPException):
    code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
    return _error(exc.status_code, code, str(exc.detail))


@app.exception_handler(psycopg.errors.UniqueViolation)
async def unique_handler(_: Request, exc: psycopg.errors.UniqueViolation):
    msg = _CONSTRAINT_MESSAGES.get(exc.diag.constraint_name or "", "A record with this value already exists")
    return _error(409, "conflict", msg)


@app.exception_handler(psycopg.errors.ForeignKeyViolation)
async def fk_handler(_: Request, __: psycopg.errors.ForeignKeyViolation):
    return _error(404, "reference_not_found", "A referenced record does not exist")


@app.exception_handler(psycopg.errors.IntegrityError)
async def integrity_handler(_: Request, __: psycopg.errors.IntegrityError):
    return _error(422, "constraint_violation", "The data violates a database constraint")


@app.exception_handler(psycopg.errors.DataError)
async def data_error_handler(_: Request, __: psycopg.errors.DataError):
    return _error(422, "invalid_data", "A value is out of range or has the wrong format")


@app.exception_handler(PoolTimeout)
@app.exception_handler(psycopg.OperationalError)
async def unavailable_handler(_: Request, exc: Exception):
    logger.error("Database unavailable: %s", exc)
    return _error(503, "database_unavailable", "The database is not available right now")


@app.exception_handler(psycopg.Error)
async def db_error_handler(_: Request, exc: psycopg.Error):
    logger.exception("Unhandled database error", exc_info=exc)
    return _error(500, "database_error", "A database error occurred")


@app.exception_handler(Exception)
async def unhandled_handler(_: Request, exc: Exception):
    logger.exception("Unhandled error", exc_info=exc)
    return _error(500, "internal_error", "Internal server error")


# ---- static frontend: must be mounted LAST --------------------------------
# Browsers refuse ES modules served as text/plain. On Windows, Python reads MIME
# types from the registry, which can map .js to text/plain; pin the right ones.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("text/css", ".css")

_frontend = Path(settings.frontend_dir)
if _frontend.is_dir():
    app.mount("/", StaticFiles(directory=_frontend, html=True), name="frontend")
else:
    logger.warning(
        "Frontend directory %s not found; the UI will not be served (API still works). "
        "Create the folder or set FRONTEND_DIR.",
        _frontend,
    )
