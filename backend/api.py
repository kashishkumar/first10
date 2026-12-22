import asyncio
import logging
import os
import re
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Annotated
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, StringConstraints

import agent
import storage
from people import hide_emails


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
    # Known only to the browser that started the search. Run links do not contain it.
    key: str = field(default_factory=lambda: secrets.token_urlsafe(32))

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


PROSPECTS_PER_SEGMENT = 3


class Person(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    url: str
    description: str = ""


class People(BaseModel):
    entities: list[Person]


def headline(description: str) -> str:
    """Parallel returns the LinkedIn record as "Title: X | Company Name: Y | ..."."""
    parts: list[str] = []
    for key in ("Title", "Company Name"):
        match = re.search(rf"(?:^|\| ){key}: ([^|]+)", description)
        value = match[1].strip() if match else ""
        if value and value.lower() not in ("self-employed", "freelance"):
            parts.append(value)
    return " · ".join(parts)


def details(description: str) -> dict[str, str]:
    """Location, start date and audience from Parallel's "Position: ... | Follower Count: N" fields."""
    found: dict[str, str] = {}
    position = re.search(r"(?:^|\| )Position: ([^|]+)", description)
    if position and (
        dated := re.search(r"\b(\d{4})-(\d{2})-\d{2}\s+(.*)$", position[1].strip())
    ):
        found["since"] = f"{dated[1]}-{dated[2]}"
        if location := dated[3].strip():
            found["location"] = location[:80]
    followers = re.search(r"(?:^|\| )Follower Count: (\d+)", description)
    if followers:
        found["followers"] = followers[1]
    return found


async def find_prospects(profile: agent.Profile) -> list[dict[str, object]]:
    """People who fit each buyer. They have not posted, so they are never leads."""
    async with httpx.AsyncClient(
        base_url="https://api.parallel.ai",
        headers={
            "x-api-key": os.environ["PARALLEL_API_KEY"],
            "parallel-beta": "findall-2025-09-15",
        },
        timeout=10,
    ) as http:

        async def search(segment: agent.Segment) -> list[Person]:
            response = await http.post(
                "/v1beta/findall/entity-search",
                json={
                    "entity_type": "people",
                    "objective": f"{segment.buyer} ({segment.label})",
                    "match_limit": 10,
                },
            )
            response.raise_for_status()
            return People.model_validate_json(response.content).entities

        results = await asyncio.gather(
            *(search(s) for s in profile.segments), return_exceptions=True
        )
    seen: set[str] = set()
    prospects: list[dict[str, object]] = []
    for segment, people in zip(profile.segments, results, strict=True):
        if isinstance(people, BaseException):
            log.error("People search failed: %s", type(people).__name__)
            continue
        kept = 0
        for person in people:
            url = urlsplit(person.url)
            role = headline(person.description)
            if (
                kept == PROSPECTS_PER_SEGMENT
                or not role
                or person.url in seen
                or url.scheme != "https"
                or url.netloc.removeprefix("www.") != "linkedin.com"
                or not url.path.startswith("/in/")
            ):
                continue
            seen.add(person.url)
            kept += 1
            prospects.append(
                {
                    "segment_id": segment.id,
                    "name": person.name,
                    "headline": role,
                    "url": person.url,
                    **details(person.description),
                }
            )
    return prospects


async def research(session_id: str, request: ResearchRequest, stream: Stream) -> None:
    profile: object = None
    sources: list[dict[str, object]] = []
    queries: list[dict[str, object]] = []
    writes: list[asyncio.Task[None]] = []
    prospects: list[dict[str, object]] = []
    lookups: list[asyncio.Task[None]] = []
    accepting_events = True

    async def add_prospects(data: object) -> None:
        try:
            found = await find_prospects(agent.Profile.model_validate(data))
        except Exception as exc:  # noqa: BLE001 - optional, so it must never fail the run
            log.error("People search failed: %s", type(exc).__name__)
            found = []
        if not found:
            stream.emit("progress", {"message": "People search returned no one"})
        prospects.extend(found)
        for prospect in found:
            stream.emit("prospect", prospect)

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
            lookups.append(asyncio.create_task(add_prospects(profile)))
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

    await asyncio.gather(*lookups)
    plan = {"sources": sources, "queries": queries, "prospects": prospects}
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
    return {"id": session_id, "stream_key": stream.key}


async def live_stream(session_id: UUID) -> Stream:
    stream = streams.get(str(session_id))
    if stream is None:
        raise HTTPException(404, "Stream not found")
    return stream


@app.get("/research/{session_id}/events", response_class=EventSourceResponse)
async def events(
    stream: Annotated[Stream, Depends(live_stream)],
    key: str = "",
    last_event_id: Annotated[int, Header(ge=0)] = 0,
) -> AsyncIterator[ServerSentEvent]:
    # Without the key, the reader may only hold a shared link.
    owner = secrets.compare_digest(key.encode(), stream.key.encode())
    cursor = min(last_event_id, len(stream.events))
    while True:
        waiter = stream._notify
        while cursor < len(stream.events):
            event = stream.events[cursor]
            if not owner:
                event = event.model_copy(update={"data": hide_emails(event.data)})
            yield event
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
    # Run links have no login.
    return {name: hide_emails(value) for name, value in session.items()}
