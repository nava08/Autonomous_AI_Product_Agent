"""FastAPI entry point. Run from backend/:  uvicorn app.main:app --reload"""
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import config
from app.routes import admin, approvals, audit, cases, prds, tickets, users
from app.seed import ensure_seeded


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_seeded()  # create tables, and seed demo data if the database is empty
    yield


app = FastAPI(title="CredResolve AI Agent", lifespan=lifespan)
app.include_router(users.router)
app.include_router(cases.router)
app.include_router(audit.router)
app.include_router(approvals.router)
app.include_router(prds.router)
app.include_router(tickets.router)
app.include_router(admin.router)


@app.get("/api/health")
def health():
    return {"status": "ok", "llm_configured": config.llm_configured()}
