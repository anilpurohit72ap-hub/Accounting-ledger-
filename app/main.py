import asyncio
import logging
import os
from contextlib import asynccontextmanager
from decimal import Decimal, InvalidOperation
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


def _alembic_config(conn):
    from alembic.config import Config
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
    cfg.attributes["connection"] = conn
    return cfg


def _server_default(col):
    """A SQL default so a NOT NULL column can be added to a table that already has rows."""
    default = col.default.arg if col.default is not None and col.default.is_scalar else None
    if default is None:
        return None
    if isinstance(default, bool):
        return text("TRUE" if default else "FALSE")
    if isinstance(default, (str, Decimal)):
        return text("'" + str(default).replace("'", "''") + "'")
    return text(str(default))


def _adopt_legacy_schema(conn) -> None:
    """Bring a database made by create_all (versions before migrations existed) up to the
    current models. Uses Alembic's schema comparison; only additive changes are applied, so no
    data is ever dropped."""
    import sqlalchemy as sa
    from alembic.autogenerate import produce_migrations
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from alembic.operations import ops as aops

    from . import models  # noqa: F401
    sqlite = conn.dialect.name == "sqlite"
    mc = MigrationContext.configure(conn, opts={"compare_type": True})
    op = Operations(mc)

    def apply(o) -> None:
        if isinstance(o, (aops.ModifyTableOps, aops.UpgradeOps)):
            for sub in o.ops:
                apply(sub)
        elif isinstance(o, aops.AddColumnOp):
            col = o.column.copy()
            col.server_default = sa.schema.DefaultClause(_server_default(col)) if _server_default(col) is not None else None
            if col.server_default is None:
                col.nullable = True  # cannot fill existing rows; the app always sets it on new rows
            log.warning("adding column %s.%s", o.table_name, col.name)
            op.add_column(o.table_name, col)
        elif isinstance(o, (aops.CreateTableOp, aops.CreateIndexOp)):
            op.invoke(o)
        elif isinstance(o, (aops.AlterColumnOp, aops.CreateForeignKeyOp)) and not sqlite:
            if isinstance(o, aops.AlterColumnOp) and o.modify_nullable is False:
                o.modify_nullable = None  # never tighten NULL rules on existing data
            log.warning("schema upgrade: %s on %s", type(o).__name__, getattr(o, "table_name", None) or getattr(o, "source_table", ""))
            op.invoke(o)
        # drops and anything else are intentionally ignored

    apply(produce_migrations(mc, Base.metadata).upgrade_ops)


def init_db(eng=None) -> None:
    """Bring the database schema up to date with Alembic migrations. On PostgreSQL an advisory
    lock stops several server workers starting together from racing each other."""
    from alembic import command
    from sqlalchemy import inspect

    with (eng or engine).begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(7262021)"))
        cfg = _alembic_config(conn)
        tables = set(inspect(conn).get_table_names())
        if "alembic_version" not in tables and "organizations" in tables:
            _adopt_legacy_schema(conn)
            command.stamp(cfg, "head")
        else:
            command.upgrade(cfg, "head")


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
    app = FastAPI(title="Ledger - Small Business Accounting", version="0.3.0", lifespan=lifespan,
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

    @app.get("/sw.js", include_in_schema=False)
    def service_worker():  # served from the root so it can control the whole app
        return FileResponse(STATIC / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})

    @app.get("/manifest.webmanifest", include_in_schema=False)
    def manifest():
        return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")

    return app


app = create_app()
