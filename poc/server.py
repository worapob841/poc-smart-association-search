"""Smart Search Chat — FastAPI backend (SSE streaming + built SPA).

Replaces the Gradio app (poc/app.py, now superseded). Streams agent.run_turn events to the
React+Vite frontend (poc/web) over Server-Sent Events. Run from the repo root:

    .venv/bin/python poc/server.py
    # or: .venv/bin/uvicorn poc.server:app --host 127.0.0.1 --port 7860

In dev, run the Vite dev server (poc/web: `npm run dev`) which proxies /api here. In prod/demo,
build the SPA (`npm run build` -> poc/web/dist) and this server serves it at /.
"""

from __future__ import annotations

import atexit
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
# make sibling modules (agent/llm/tools/...) importable whether launched as a file or with uvicorn
sys.path.insert(0, _HERE)

from dotenv import load_dotenv

# poc/.env carries the llama.cpp/image knobs (LLM_BASE_URL, etc.); the repo-root .env (DB creds) is
# loaded by smart_search.config. Order is irrelevant — the key sets don't overlap.
load_dotenv(os.path.join(_HERE, ".env"))

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.concurrency import iterate_in_threadpool

from smart_search import db

import agent

atexit.register(db.close_pool)

# Create + warm the read-only DB pool HERE, at import time in the main thread, before uvicorn's
# event loop starts. If left lazy, the first request creates the pool inside an anyio worker thread
# (run_turn runs via iterate_in_threadpool) and psycopg_pool times out acquiring connections.
try:
    db.get_pool().wait(timeout=10.0)
except Exception as _e:  # DB down/unreachable -> start anyway; tool calls surface honest errors
    print(f"[warn] DB pool warm-up failed ({type(_e).__name__}: {_e}); "
          "tool calls will error until the database is reachable", file=sys.stderr)

app = FastAPI(title="Smart Search Chat")

_DIST = os.path.join(_HERE, "web", "dist")


class ChatRequest(BaseModel):
    message: str
    history: list[dict] = []


def _sse(event: dict) -> str:
    """One SSE record: a `data:` JSON line followed by a blank line."""
    return "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"


@app.post("/api/chat")
async def chat(req: ChatRequest) -> StreamingResponse:
    async def event_stream():
        # agent.run_turn is a synchronous generator; iterate it in a threadpool so each step
        # (LLM round-trips, tool/DB calls) never blocks the event loop.
        try:
            async for event in iterate_in_threadpool(agent.run_turn(req.message, req.history)):
                yield _sse(event)
        except Exception as e:  # backstop; run_turn already emits {"type":"error",...} for LLM faults
            yield _sse({"type": "error", "message": f"{type(e).__name__}: {e}"})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/api/health")
async def health() -> dict:
    return {"status": "ok"}


# Serve the built SPA at / (registered AFTER /api/* so API routes win). If the build is missing,
# expose a short note instead of crashing.
if os.path.isdir(_DIST):
    app.mount("/", StaticFiles(directory=_DIST, html=True), name="spa")
else:
    @app.get("/", response_class=HTMLResponse)
    async def _build_me() -> str:
        return (
            "<!doctype html><meta charset='utf-8'>"
            "<title>Smart Search Chat</title>"
            "<body style='font-family:system-ui;max-width:42rem;margin:3rem auto;padding:0 1rem'>"
            "<h1>Smart Search Chat</h1>"
            "<p>The frontend is not built yet. Build it, then reload:</p>"
            "<pre>cd poc/web &amp;&amp; npm install &amp;&amp; npm run build</pre>"
            "<p>Or run the dev server (<code>npm run dev</code>), which proxies "
            "<code>/api</code> to this backend.</p>"
            "<p>API is live: <code>GET /api/health</code>, <code>POST /api/chat</code>.</p>"
            "</body>"
        )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app,
        host=os.environ.get("POC_HOST", "127.0.0.1"),
        port=int(os.environ.get("POC_PORT", "7860")),
    )
