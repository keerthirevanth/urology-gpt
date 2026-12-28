"""Local web app:  python -m urogpt.app   then open http://127.0.0.1:8000

There is no login yet, so it listens on this computer only and the role is fixed by the
server. A browser can never choose its own role.
"""
import json
import os
import sqlite3
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .answer import answer
from .config import DATA, DOCS_DIR, ROLES
from .local_llm import settings
from .retrieve import Retriever

ROLE = os.environ.get("UROGPT_ROLE", "mr_bd")
LOG_DB = Path(os.environ.get("UROGPT_LOG_DB", DATA / "usage.db"))
STATIC = Path(__file__).parent / "static"


def log_db() -> sqlite3.Connection:
    con = sqlite3.connect(LOG_DB, timeout=10)
    con.execute("CREATE TABLE IF NOT EXISTS queries (id INTEGER PRIMARY KEY, at REAL, role TEXT, question TEXT, "
                "mode TEXT, answer TEXT, sources TEXT, seconds REAL, rating TEXT)")
    return con


@asynccontextmanager
async def lifespan(app: FastAPI):
    if ROLE not in ROLES:
        raise RuntimeError(f"UROGPT_ROLE must be one of {ROLES}")
    if ROLE == "patient":
        raise RuntimeError("The patient assistant is not built: it needs medical sign-off first.")
    settings()  # stop now, with a clear message, if settings.json is wrong
    app.state.retriever = Retriever()
    yield


app = FastAPI(title="Urology GPT", lifespan=lifespan)


class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=1000)


class Rating(BaseModel):
    id: int
    rating: Literal["up", "down"]


@app.get("/")
def home():
    return FileResponse(STATIC / "index.html")


@app.get("/api/sources")
def sources(request: Request):
    return request.app.state.retriever.sources(ROLE)


@app.get("/documents/{doc_id}")
def document(doc_id: str, request: Request):
    name = request.app.state.retriever.file(doc_id, ROLE)
    path = (DOCS_DIR / name).resolve() if name else None
    if not path or not path.is_relative_to(DOCS_DIR.resolve()) or not path.is_file():
        raise HTTPException(404, "Document not found")
    pdf = path.suffix.lower() == ".pdf"
    return FileResponse(path, filename=path.name, content_disposition_type="inline" if pdf else "attachment",
                        headers={"X-Content-Type-Options": "nosniff"})


@app.post("/api/ask")
def ask(body: Ask, request: Request):
    t = time.time()
    result = answer(body.question.strip(), ROLE, request.app.state.retriever)
    con = log_db()
    with con:
        qid = con.execute(
            "INSERT INTO queries (at, role, question, mode, answer, sources, seconds) VALUES (?,?,?,?,?,?,?)",
            (t, ROLE, body.question, result.mode, result.text,
             json.dumps([s["doc_id"] for s in result.sources]), time.time() - t)).lastrowid
    con.close()
    return {"id": qid, **result.as_dict()}


@app.post("/api/rate")
def rate(body: Rating):
    con = log_db()
    with con:
        n = con.execute("UPDATE queries SET rating = ? WHERE id = ?", (body.rating, body.id)).rowcount
    con.close()
    if not n:
        raise HTTPException(404, "No such answer")
    return {"ok": True}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", 8000)))
