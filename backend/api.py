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
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, StringConstraints

import agent
import people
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
    allow_headers=["Content-Type", "Last-Event-ID", "Authorization"],
)
log = logging.getLogger(__name__)


class ResearchRequest(BaseModel):
    startup_description: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)
    ]
    model: agent.Model = agent.DEFAULT_MODEL


@dataclass
class Stream:
    owner_key: str = field(default="", repr=False)
    contacts: dict[str, tuple[people.Identity, str]] = field(default_factory=dict)
    emails: dict[str, asyncio.Task[str | None]] = field(
        default_factory=dict, repr=False
    )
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


PROSPECTS_PER_SEGMENT = 3


class Person(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    url: str
    description: str = ""


class People(BaseModel):
    entities: list[Person]


def details(description: str) -> dict[str, str]:
    found: dict[str, str] = {}
    fields: dict[str, str] = {}
    for part in description.split("|"):
        key, _, value = part.strip().partition(":")
        fields.setdefault(key, value.strip())
    title = fields.get("Title", "")
    generic = {"self-employed", "freelance"}
    if title.lower() in generic:
        title = ""
    company = fields.get("Company Name", "")
    # Some current positions have the exact title after the company name.
    if title and not company:
        position = fields.get("Position", "").split("  ", 1)[0]
        if position.endswith(" " + title):
            company = position.removesuffix(" " + title).strip()
    if company and company.lower() not in generic:
        found["company"] = company
    if title or "company" in found:
        found["headline"] = " · ".join(filter(None, [title, found.get("company")]))
    dated = re.search(
        r"\b(\d{4}-(?:0[1-9]|1[0-2]))-\d{2}(?:\s+(.*))?$", fields.get("Position", "")
    )
    if dated:
        found["since"] = dated[1]
    # Parallel appends a country code and duplicate administrative areas.
    inferred = re.split(
        r" [A-Z]{2}  +", fields.get("Inferred Location", ""), maxsplit=1
    )[0]
    for key, location in (
        ("location", fields.get("Location")),
        ("location", dated[2] if dated else None),
        ("inferred_location", inferred),
    ):
        if location and location.lower() not in {
            "unknown",
            "n/a",
            "none",
            "null",
            "remote",
        }:
            found[key] = location[:80]
            break
    followers = re.search(r"(?:^|\| )Follower Count: (\d+)", description)
    if followers:
        found["followers"] = followers[1]
    return found


async def find_prospects(profile: agent.Profile) -> list[dict[str, object]]:
    """Job-title matches are independent of verified posts."""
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
    for segment, matches in zip(profile.segments, results, strict=True):
        if isinstance(matches, BaseException):
            log.error("People search failed: %s", type(matches).__name__)
            continue
        kept = 0
        for person in matches:
            url = urlsplit(person.url)
            facts = details(person.description)
            if (
                kept == PROSPECTS_PER_SEGMENT
                or not facts.get("headline")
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
                    "url": person.url,
                    **facts,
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
            if stream.owner_key and prospect.get("company"):
                contact = people.Contact.model_validate(
                    {"display_name": prospect["name"], "company": prospect["company"]}
                )
                claim = people.claimed_identity(contact)
                if claim and claim.company:
                    stream.contacts[str(prospect["url"])] = (
                        people.Identity(claim.name, claim.company, None),
                        secrets.token_hex(16),
                    )
                    prospect["can_lookup_email"] = True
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
async def start(
    request: ResearchRequest,
    response: Response,
    authorization: Annotated[str, Header()] = "",
) -> dict[str, str]:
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
    access = os.getenv("FIRST10_LOOKUP_ACCESS")
    if (
        access
        and os.getenv("FIRST10_TREG_TOKEN")
        and secrets.compare_digest(authorization.encode(), f"Bearer {access}".encode())
    ):
        response.headers["Cache-Control"] = "private, no-store"
        stream.owner_key = secrets.token_urlsafe(32)
        return {"id": session_id, "owner_key": stream.owner_key}
    return {"id": session_id}


async def live_stream(session_id: UUID) -> Stream:
    stream = streams.get(str(session_id))
    if stream is None:
        raise HTTPException(404, "Stream not found")
    return stream


class EmailRequest(BaseModel):
    url: str


@app.post("/research/{session_id}/email")
async def lookup_email(
    request: EmailRequest,
    response: Response,
    stream: Annotated[Stream, Depends(live_stream)],
    authorization: Annotated[str, Header()] = "",
) -> dict[str, str | None]:
    if not stream.owner_key or not secrets.compare_digest(
        authorization.encode(), f"Bearer {stream.owner_key}".encode()
    ):
        raise HTTPException(403, "Only the live run owner can look up email")
    contact = stream.contacts.get(request.url)
    if contact is None:
        raise HTTPException(404, "No eligible prospect")
    response.headers["Cache-Control"] = "private, no-store"
    task = stream.emails.get(request.url)
    if task is None:
        identity, request_id = contact
        task = stream.emails[request.url] = asyncio.create_task(
            people.prospect_email(identity, request.url, request_id)
        )
    try:
        return {"email": await asyncio.shield(task)}
    except (httpx.HTTPError, ValueError, TimeoutError):
        if stream.emails.get(request.url) is task:
            del stream.emails[request.url]
        raise HTTPException(503, "Email lookup unavailable") from None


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
