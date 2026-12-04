from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import auth, bugs, projects
from .db import ROOT


@asynccontextmanager
async def lifespan(app):
    with psycopg.connect() as db:
        db.execute((ROOT / "schema.sql").read_text(encoding="utf-8"))
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
app.include_router(auth.router)
app.include_router(projects.router)
app.include_router(bugs.router)
