"""
server.py
=========
FastAPI backend: single-password login (see backend/auth.py) + a protected
/api/chat endpoint that runs the Gmail LangGraph agent. Also serves the
frontend/ folder as static files, so this one process is your whole app.

CONCEPT - why the frontend HTML/CSS/JS files are NOT password-protected but
/api/chat IS: the frontend shell contains no data of yours, just UI code -
there's nothing to protect there. The only place your actual Gmail data
flows through is /api/chat, so that's the boundary we guard. This mirrors
how real web apps work: static assets are public, APIs are authenticated.

Run:
    uvicorn backend.server:app --reload --port 8000
Then open http://127.0.0.1:8000
"""

import os
import secrets
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Dict, List

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv()

# Make agent/graph.py importable
sys.path.append(str(Path(__file__).parent.parent / "agent"))
from graph import build_agent  # noqa: E402

from backend.auth import (  # noqa: E402
    SESSION_COOKIE_NAME,
    create_session_token,
    verify_password,
    verify_session_token,
)

FRONTEND_DIR = Path(__file__).parent.parent / "frontend"

# In-memory per-browser chat history: {chat_session_id: [{"role": ..., "content": ...}]}
# Fine for a single-user local app. A multi-user version would use Redis/a DB instead.
_chat_histories: Dict[str, List[dict]] = {}
_agent = None  # built once at startup, reused across requests


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _agent
    _agent = await build_agent()  # connects to the Gmail MCP server ONCE, not per-request
    yield


app = FastAPI(lifespan=lifespan)


class LoginRequest(BaseModel):
    password: str


class ChatRequest(BaseModel):
    message: str


def _is_authenticated(request: Request) -> bool:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    return verify_session_token(token)


@app.post("/api/login")
def login(payload: LoginRequest, response: Response):
    if not verify_password(payload.password):
        raise HTTPException(status_code=401, detail="Incorrect password")

    token = create_session_token()
    max_age_seconds = int(os.getenv("SESSION_MAX_AGE_MINUTES", "720")) * 60
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,       # JS on the page can't read this cookie - blocks XSS token theft
        samesite="lax",
        max_age=max_age_seconds,
    )

    chat_session_id = secrets.token_hex(16)
    _chat_histories[chat_session_id] = []
    response.set_cookie(
        key="chat_session_id",
        value=chat_session_id,
        httponly=True,
        samesite="lax",
        max_age=max_age_seconds,
    )

    return {
        "ok": True,
        "display_name": os.getenv("APP_DISPLAY_NAME", "You"),
        "display_email": os.getenv("APP_DISPLAY_EMAIL", ""),
    }


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE_NAME)
    response.delete_cookie("chat_session_id")
    return {"ok": True}


@app.get("/api/session")
def session(request: Request):
    if not _is_authenticated(request):
        return {"authenticated": False}
    return {
        "authenticated": True,
        "display_name": os.getenv("APP_DISPLAY_NAME", "You"),
        "display_email": os.getenv("APP_DISPLAY_EMAIL", ""),
    }


@app.post("/api/chat")
async def chat(payload: ChatRequest, request: Request):
    if not _is_authenticated(request):
        raise HTTPException(status_code=401, detail="Not authenticated")

    chat_session_id = request.cookies.get("chat_session_id", "default")
    history = _chat_histories.setdefault(chat_session_id, [])

    history.append({"role": "user", "content": payload.message})

    # Keep only the last few turns - the agent doesn't need full chat history to
    # answer a fresh Gmail query, and trimming protects the Groq free-tier TPM budget.
    trimmed_history = history[-10:]

    result = await _agent.ainvoke({"messages": trimmed_history})
    final_message = result["messages"][-1]
    reply_text = final_message.content

    history.append({"role": "assistant", "content": reply_text})

    return {"response": reply_text}


# Mounted LAST so /api/* routes above always take priority over static files
app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
