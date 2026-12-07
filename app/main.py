import asyncio
import logging
import os
from contextlib import asynccontextmanager
from decimal import InvalidOperation
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError

from .db import Base, engine
from .routers import core, integrations, transactions
from .services.ledger import LedgerError

STATIC = Path(__file__).parent / "static"
log = logging.getLogger(__name__)


def init_db() -> None:
    """Create missing tables. On PostgreSQL an advisory lock stops several server
    workers starting together from racing each other."""
    with engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(7262021)"))
        Base.metadata.create_all(conn)


async def _scheduler(interval: int) -> None:
    """Background jobs: generate due recurring invoices. Safe across workers (row locks)."""
    from datetime import date

    from .db import SessionLocal
    from .services.recurring import run_due

    def tick():
        db = SessionLocal()
        try:
            run_due(db, date.today())
        finally:
            db.close()

    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception:  # noqa: BLE001 - keep the scheduler alive
            log.exception("scheduled job failed")
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = None
    if os.getenv("RUN_SCHEDULER", "1") == "1":
        task = asyncio.create_task(_scheduler(int(os.getenv("SCHEDULER_INTERVAL_SECONDS", "900"))))
    yield
    if task:
        task.cancel()


def create_app(create_tables: bool = True) -> FastAPI:
    app = FastAPI(title="Ledger - Small Business Accounting", version="0.2.0", lifespan=lifespan,
                  description="Double-entry accounting for small businesses in the US and India.")

    if create_tables:
        init_db()

    @app.exception_handler(LedgerError)
    async def ledger_error(_: Request, exc: LedgerError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(InvalidOperation)
    async def bad_number(_: Request, exc: InvalidOperation):
        return JSONResponse(status_code=400, content={"detail": "Number is out of range"})

    @app.exception_handler(IntegrityError)
    async def integrity_error(_: Request, exc: IntegrityError):
        return JSONResponse(status_code=409, content={"detail": "Conflicting change (duplicate or concurrent update); please retry"})

    @app.exception_handler(OperationalError)
    async def operational_error(_: Request, exc: OperationalError):
        return JSONResponse(status_code=503, content={"detail": "Database busy; please retry"})

    app.include_router(core.router)
    app.include_router(transactions.router)
    app.include_router(integrations.router)

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    return app


app = create_app()
