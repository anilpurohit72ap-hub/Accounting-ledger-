from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .db import Base, engine
from .routers import core, transactions
from .services.ledger import LedgerError

STATIC = Path(__file__).parent / "static"


def create_app(create_tables: bool = True) -> FastAPI:
    app = FastAPI(title="Ledger - Small Business Accounting", version="0.1.0",
                  description="Double-entry accounting for small businesses in the US and India.")

    if create_tables:
        Base.metadata.create_all(engine)

    @app.exception_handler(LedgerError)
    async def ledger_error(_: Request, exc: LedgerError):
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    app.include_router(core.router)
    app.include_router(transactions.router)

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(STATIC / "index.html")

    return app


app = create_app()
