import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from .db import init_db
from .routers import auth, catalog, internal, tickets

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="90+ api", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json",
              redoc_url=None)


@app.get("/healthz")
@app.get("/api/healthz")
def healthz():
    return {"status": "ok"}


for module in (auth, catalog, tickets, internal):
    app.include_router(module.router)
