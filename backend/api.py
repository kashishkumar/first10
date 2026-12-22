import asyncio
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, StringConstraints

import agent
import storage


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    close = getattr(storage, "close", None)
    if callable(close):
        result = close()
        if asyncio.iscoroutine(result):
            await result


app = FastAPI(title="First10", lifespan=_lifespan)
origins = {"http://localhost:3000"}
if origin := os.getenv("FRONTEND_ORIGIN"):
    origins.add(origin.rstrip("/"))
app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(origins),
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Last-Event-ID"],
)
log = logging.getLogger(__name__)


class ResearchRequest(BaseModel):
    startup_description: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]
    model: agent.Model = agent.DEFAULT_MODEL


@dataclass
class Stream:
    events: list[ServerSentEvent] = field(default_factory=list[ServerSentEvent])
    _notify: asyncio.Event = field(default_factory=asyncio.Event)

    def emit(self, kind: str, data: dict[str, object]) -> None:
        self.events.append(
            ServerSentEvent(event=kind, data=data, id=str(len(self.events) + 1))
        )
        # Wake every concurrent SSE subscriber without any waiter clearing the event.
        self._notify.set()
        self._notify = asyncio.Event()


# One Railway worker owns live streams. Supabase owns durable replay.
streams: dict[str, Stream] = {}
tasks: set[asyncio.Task[None]] = set()
capacity = asyncio.BoundedSemaphore(3)


async def research(session_id: str, request: ResearchRequest, stream: Stream) -> None:
    profile: object = None
    sources: list[dict[str, object]] = []
    queries: list[dict[str, object]] = []
    writes: list[asyncio.Task[None]] = []
    accepting_events = True

    def emit(kind: str, data: dict[str, object]) -> None:
        nonlocal profile
        if not accepting_events:
            return
        stream.emit(kind, data)
        if kind == "lead":
            writes.append(asyncio.create_task(storage.save_lead(session_id, data)))
        elif kind == "source":
            sources.append(data)
        elif "profile" in data:
            profile = data["profile"]
            writes.append(
                asyncio.create_task(
                    storage.save_plan(
                        session_id,
                        profile,
                        {"sources": list(sources), "queries": list(queries)},
                    )
                )
            )
        elif "search" in data:
            queries.append(data)

    try:
        status, _ = await agent.run(request.startup_description, emit, request.model)
    except TimeoutError:
        status = "partial"
    except Exception as exc:  # noqa: BLE001 - terminate SSE without leaking provider errors
        log.error("Research failed: %s", type(exc).__name__)
        status = "failed"
    finally:
        # A sibling researcher can outlive the first failure in asyncio.gather.
        accepting_events = False

    plan = {"sources": sources, "queries": queries}
    results = await asyncio.gather(
        *writes, storage.save_plan(session_id, profile, plan), return_exceptions=True
    )
    if any(isinstance(result, BaseException) for result in results):
        status = "failed"
    try:
        await storage.finish_session(session_id, status)
    except Exception as exc:  # noqa: BLE001 - even malformed responses must close the stream
        log.error("Session update failed: %s", type(exc).__name__)
        status = "failed"
    if status == "failed":
        stream.emit("error", {"message": "Research could not be completed."})
    else:
        stream.emit("done", {"status": status})
    asyncio.get_running_loop().call_later(300, streams.pop, session_id, None)


@app.get("/health")
async def health() -> dict[str, bool]:
    return {"ok": True}


@app.post("/research")
async def start(request: ResearchRequest) -> dict[str, str]:
    if capacity.locked():
        raise HTTPException(429, "Research at capacity. Try again shortly.")
    await capacity.acquire()
    try:
        session_id = await storage.create_session(
            request.startup_description, request.model
        )
    except (httpx.HTTPError, ValueError, LookupError):
        capacity.release()
        raise HTTPException(503, "Session storage unavailable") from None
    except BaseException:
        capacity.release()
        raise
    stream = streams[session_id] = Stream()
    task = asyncio.create_task(research(session_id, request, stream))
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    task.add_done_callback(lambda _: capacity.release())
    return {"id": session_id}


async def live_stream(session_id: UUID) -> Stream:
    stream = streams.get(str(session_id))
    if stream is None:
        raise HTTPException(404, "Stream not found")
    return stream


@app.get("/research/{session_id}/events", response_class=EventSourceResponse)
async def events(
    stream: Annotated[Stream, Depends(live_stream)],
    last_event_id: Annotated[int, Header(ge=0)] = 0,
) -> AsyncIterator[ServerSentEvent]:
    cursor = min(last_event_id, len(stream.events))
    while True:
        waiter = stream._notify
        while cursor < len(stream.events):
            yield stream.events[cursor]
            cursor += 1
        if cursor and stream.events[-1].event in ("done", "error"):
            return
        try:
            await asyncio.wait_for(waiter.wait(), timeout=15)
        except TimeoutError:
            yield ServerSentEvent(comment="keepalive")


@app.get("/research/{session_id}")
async def replay(session_id: UUID) -> dict[str, object]:
    try:
        session = await storage.get_session(str(session_id))
    except (httpx.HTTPError, ValueError, LookupError):
        raise HTTPException(503, "Session storage unavailable") from None
    if session is None:
        raise HTTPException(404, "Session not found")
    return session
