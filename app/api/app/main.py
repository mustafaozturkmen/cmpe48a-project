import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .config import TEST_MODE
from .db import init_db
from .routers import auth, catalog, internal, tickets

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


# Swagger UI and the OpenAPI schema are served only in test mode (local/test stack), never in production.
app = FastAPI(title="90+ api", lifespan=lifespan,
              docs_url="/api/docs" if TEST_MODE else None,
              openapi_url="/api/openapi.json" if TEST_MODE else None,
              redoc_url=None)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # FastAPI's default 422 list shape, minus `input`/`ctx`: they may hold NaN/Infinity or exception
    # objects that can't be serialised (which would turn a 422 into a 500).
    errors = [{k: v for k, v in err.items() if k not in ("input", "ctx")} for err in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


@app.get("/healthz")
@app.get("/api/healthz")
def healthz():
    return {"status": "ok"}


for module in (auth, catalog, tickets, internal):
    app.include_router(module.router)
