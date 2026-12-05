"""Nexus web app: FastAPI + Server-Sent Events streaming of real agent progress."""
from __future__ import annotations

import asyncio
import json
import os
import time
from collections import deque

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from langchain_core.callbacks import UsageMetadataCallbackHandler

load_dotenv()

from nexus.deps import Deps  # noqa: E402
from nexus.graph import graph  # noqa: E402

STATIC = os.path.join(os.path.dirname(__file__), "static")
RUNS_PER_HOUR = int(os.getenv("RUNS_PER_HOUR", "6"))
HEARTBEAT_SECONDS = 10
_hits: dict[str, deque] = {}

app = FastAPI(title="Nexus Research", version="2.0.0")


def _allow(ip: str) -> bool:
    now, q = time.monotonic(), _hits.setdefault(ip, deque())
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= RUNS_PER_HOUR:
        return False
    q.append(now)
    return True


def _sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def to_event(node: str, update: dict) -> dict | None:
    """Translate a LangGraph node update into a small UI event."""
    if node == "plan":
        return {"type": "plan", "sub_questions": update["sub_questions"]}
    if node == "research":
        srcs = update.get("raw_sources", [])
        return {"type": "research", "question": srcs[0]["question"] if srcs else None,
                "sources": [{"title": s["title"], "url": s["url"]} for s in srcs],
                "findings": len(update.get("raw_findings", []))}
    if node == "synthesize":
        return {"type": "draft", "sources": len(update.get("sources", []))}
    if node == "verify":
        v = update.get("verification", {})
        return {"type": "verify", "checked": v.get("checked", 0), "supported": v.get("supported", 0),
                "unchecked": v.get("unchecked", 0), "removed": v.get("removed", [])}
    if node == "critique":
        return {"type": "critique", **update["critique"]}
    return None


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))


@app.get("/api/health")
def health():
    from nexus.llm import describe

    return {"status": "ok", "llm": describe()}


@app.get("/api/research/stream")
async def research_stream(request: Request, topic: str = Query(min_length=3, max_length=300)):
    ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "?")).split(",")[0]
    if not _allow(ip.strip()):
        raise HTTPException(429, "Research limit reached for this hour. Please try again later.")

    async def events():
        usage = UsageMetadataCallbackHandler()
        config = {"configurable": {"deps": Deps()}, "callbacks": [usage], "recursion_limit": 50}
        started = time.perf_counter()
        final: dict = {}
        stream = graph.astream({"topic": topic.strip()}, config, stream_mode="updates").__aiter__()
        pending = None
        try:
            while True:
                pending = pending or asyncio.ensure_future(stream.__anext__())
                done, _ = await asyncio.wait({pending}, timeout=HEARTBEAT_SECONDS)
                if not done:
                    # Keep proxies and serverless hosts from closing a quiet stream while agents work.
                    yield ": keep-alive\n\n"
                    continue
                try:
                    chunk = pending.result()
                except StopAsyncIteration:
                    break
                pending = None
                for node, update in chunk.items():
                    if node == "finalize":
                        final = update
                    elif (event := to_event(node, update or {})) is not None:
                        yield _sse(event)
            metrics = final.get("metrics", {})
            metrics["seconds"] = round(time.perf_counter() - started, 1)
            metrics["tokens"] = sum(u.get("total_tokens", 0) for u in usage.usage_metadata.values())
            yield _sse({"type": "done", "report": final.get("final_report", ""), "metrics": metrics,
                        "critique": final.get("critique")})
        except Exception as exc:  # surface errors to the UI instead of a dropped stream
            yield _sse({"type": "error", "message": str(exc)[:300]})

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


if __name__ == "__main__":
    import uvicorn

    # Same address as `uvicorn app:app`; hosts and Docker run uvicorn directly with their own host/port.
    uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 8000)))
