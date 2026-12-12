"""FastAPI entry point. Run from backend/:  uvicorn app.main:app --reload"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import config
from app.routes import admin, approvals, audit, cases, notifications, prds, tickets, users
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
app.include_router(notifications.router)


@app.get("/api/health")
def health():
    settings = config.llm_settings()
    configured = settings.is_configured()
    return {"status": "ok", "llm_configured": configured, "llm_model": settings.model if configured else None}


# Serve the built React app (frontend/dist) from the same server, if it has been built.
# Mounted last, so every /api route above takes precedence.
UI_DIST = config.PROJECT_ROOT / "frontend" / "dist"
if UI_DIST.exists():
    app.mount("/", StaticFiles(directory=UI_DIST, html=True), name="ui")
