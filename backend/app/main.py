"""FastAPI entry point. Run from backend/:  uvicorn app.main:app --reload"""
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import config


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Runs once when the server starts.
    yield


app = FastAPI(title="CredResolve AI Agent", lifespan=lifespan)


@app.get("/api/health")
def health():
    return {"status": "ok", "llm_configured": config.llm_configured()}
