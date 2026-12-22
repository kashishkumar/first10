import asyncio
import json
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

import agent
import api
import storage

pytestmark = pytest.mark.anyio
SESSION = str(uuid4())
START = {"startup_description": "  Scheduling  "}
PROFILE = {
    "problem_statement": "Scheduling shifts",
    "segments": [
        {
            "id": role,
            "label": role.title(),
            "buyer": "owner",
            "user": role,
            "pain": "Scheduling",
            "workaround": "Calendar",
            "vocabulary": ["shifts"],
            "communities": ["forum"],
        }
        for role in ("manager", "owner")
    ],
}
SOURCE: dict[str, object] = {
    "name": "forum",
    "chosen": True,
    "reason": "relevant requests",
}
QUERIES: list[dict[str, object]] = [
    {"search": f"{role} scheduling", "site": "forum", "segment_id": role}
    for role in ("manager", "owner")
]
EVIDENCE = [
    {"signal": "problem_matches", "quote": "I lose three hours a week to scheduling"}
]
FIRST: dict[str, object] = {
    "source_url": "https://example.invalid/1",
    "score": 73,
    "segment_id": "manager",
    "evidence": EVIDENCE,
    "score_breakdown": {
        "explicit": 80,
        "semantic": 70,
        "context": 60,
        "mode": "full",
        "weights": {"explicit": 0.5, "semantic": 0.3, "context": 0.2},
        "embedding_model": "openai/text-embedding-3-small",
    },
}
SECOND: dict[str, object] = {
    "source_url": "https://example.invalid/a?id=2",
    "score": 74,
    "segment_id": None,
    "evidence": EVIDENCE,
    "score_breakdown": {
        "explicit": 80,
        "semantic": None,
        "context": 60,
        "mode": "partial",
        "weights": {"explicit": 5 / 7, "semantic": 0, "context": 2 / 7},
        "embedding_model": None,
    },
}
PROSPECT: dict[str, object] = {
    "segment_id": "owner",
    "name": "Jane Doe",
    "headline": "Owner · Example Diner",
    "url": "https://linkedin.com/in/example",
}
TIED = {**SECOND, "source_url": "https://example.invalid/Z?id=1"}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def session(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    row: dict[str, object] = {}
    leads: list[dict[str, object]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            assert request.url.params["id"].startswith("eq.")
            return httpx.Response(200, json=[row] if row else [])
        body = json.loads(request.content)
        if request.url.path == "/leads":
            assert body.pop("session_id") == SESSION
            assert set(body) == {"source_url", "score", "evidence"}
            leads.append(body)
            return httpx.Response(201)
        if request.method == "POST":
            row.update(id=SESSION, status="running", leads=leads)
        else:
            assert request.url.params["id"] == f"eq.{SESSION}"
        row.update(body)
        return httpx.Response(200, json=[{"id": SESSION}])

    monkeypatch.setattr(
        storage,
        "_client",
        lambda: httpx.AsyncClient(
            base_url="https://storage.test", transport=httpx.MockTransport(handle)
        ),
    )
    return row


@pytest.fixture
async def client(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[httpx.AsyncClient]:
    monkeypatch.setattr(agent, "run", AsyncMock(return_value=("done", [])))
    monkeypatch.setattr(api, "streams", {})
    monkeypatch.setattr(api, "find_prospects", AsyncMock(return_value=[PROSPECT]))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api.app), base_url="http://test"
    ) as http:
        yield http


def events(response: httpx.Response) -> list[tuple[str, object]]:
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    result: list[tuple[str, object]] = []
    for block in response.text.strip().split("\n\n"):
        if block.startswith("event:"):
            fields = dict(line.split(": ", 1) for line in block.splitlines())
            result.append((fields["event"], json.loads(fields["data"])))
    return result


async def test_validate_before_starting(
    client: httpx.AsyncClient, session: dict[str, object]
) -> None:
    for body in ({}, {"startup_description": "  "}, {**START, "model": "unknown"}):
        assert (await client.post("/research", json=body)).status_code == 422
    assert not session
    assert isinstance(agent.run, AsyncMock)
    agent.run.assert_not_called()


async def test_buffered_events_and_ranked_replay(client: httpx.AsyncClient) -> None:
    async def run(
        startup: str, emit: agent.Emit, model: agent.Model
    ) -> tuple[str, list[agent.Lead]]:
        emit("progress", {"profile": PROFILE})
        emit("source", SOURCE)
        for query in QUERIES:
            emit("progress", query)
        for lead in (FIRST, SECOND, TIED):
            emit("lead", lead)
        return "done", []

    assert isinstance(agent.run, AsyncMock)
    agent.run.side_effect = run
    model = "anthropic/claude-haiku-5.5"
    response = await client.post("/research", json={**START, "model": model})
    assert response.json() == {
        "id": SESSION,
        "stream_key": api.streams[SESSION].key,
    }
    await asyncio.wait_for(asyncio.gather(*api.tasks), timeout=2)
    url = f"/research/{SESSION}"
    expected = [
        ("progress", {"profile": PROFILE}),
        ("source", SOURCE),
        ("progress", QUERIES[0]),
        ("progress", QUERIES[1]),
        ("lead", FIRST),
        ("lead", SECOND),
        ("lead", TIED),
        ("prospect", PROSPECT),
        ("done", {"status": "done"}),
    ]
    assert events(await client.get(url + "/events")) == expected
    assert (
        events(await client.get(url + "/events", headers={"Last-Event-ID": "4"}))
        == expected[4:]
    )
    saved = {
        "id": SESSION,
        "model": model,
        "startup_description": "Scheduling",
        "status": "done",
        "customer_profile": PROFILE,
        "research_plan": {
            "sources": [SOURCE],
            "queries": QUERIES,
            "prospects": [PROSPECT],
        },
        "leads": [TIED, SECOND, FIRST],
    }
    api.streams.clear()
    agent.run.reset_mock()
    assert (await client.get(url)).json() == saved
    agent.run.assert_not_called()


async def test_legacy_replay_preserves_original_evidence(
    client: httpx.AsyncClient,
    session: dict[str, object],
) -> None:
    session.update(
        {
            "id": SESSION,
            "status": "partial",
            "customer_profile": {"buyer": "manager"},
            "leads": [
                {
                    "source_url": "https://example.invalid/1",
                    "score": 25,
                    "evidence": EVIDENCE,
                }
            ],
        }
    )
    assert (await client.get(f"/research/{SESSION}")).json() == session
    assert isinstance(agent.run, AsyncMock)
    agent.run.assert_not_called()


async def test_shared_links_never_expose_emails(
    client: httpx.AsyncClient, session: dict[str, object]
) -> None:
    quote = "email me at jane@acme.com"
    contact = {
        "display_name": "Jane Doe",
        "handle": "jdoe",
        "profile_url": "https://github.com/jdoe",
        "reach_via": "email",
        "email": "jane@acme.com",
        "email_status": "verified",
        "email_source": "hunter",
        "bio": "Ops | jane@acme.com",
    }
    lead = {**FIRST, "contact": contact, "evidence": [{"signal": "s", "quote": quote}]}

    async def run(
        startup: str, emit: agent.Emit, model: agent.Model
    ) -> tuple[str, list[agent.Lead]]:
        emit("lead", lead)
        return "done", []

    assert isinstance(agent.run, AsyncMock)
    agent.run.side_effect = run
    idea = "Scheduling for jane@acme.com"
    started = await client.post("/research", json={"startup_description": idea})
    key = started.json()["stream_key"]
    assert len(key) >= 43 and api.Stream().key != key
    await asyncio.wait_for(asyncio.gather(*api.tasks), timeout=2)
    url = f"/research/{SESSION}"

    # A shared link never unlocks emails, even when it connects first.
    responses = [
        await client.get(url + "/events"),
        await client.get(url + "/events?key="),
        await client.get(url + "/events?key=%C3%A9"),
        await client.get(url + f"/events?key={SESSION}"),
        await client.get(url),
    ]
    for response in responses:
        assert response.status_code == 200
        assert "acme.com" not in response.text and "hunter" not in response.text
        assert key not in response.text
    # The owner can still read them afterwards, and again after a dropped connection.
    for _ in range(2):
        owned = await client.get(url + "/events", params={"key": key})
        assert events(owned)[0] == ("lead", lead)

    stream, replay = responses[0], responses[-1]
    assert replay.json()["startup_description"] == "Scheduling for [email hidden]"
    shared = replay.json()["leads"][0]
    assert events(stream)[0] == ("lead", shared)
    assert shared["contact"] == {
        **contact,
        "email": None,
        "email_status": None,
        "email_source": None,
        "bio": "Ops | [email hidden]",
    }
    # Only the reader's copy is redacted.
    assert "jane@acme.com" in json.dumps(session["leads"])


@pytest.mark.parametrize("suffix", ["", "/events"])
async def test_unknown_session(client: httpx.AsyncClient, suffix: str) -> None:
    assert (await client.get(f"/research/{uuid4()}{suffix}")).status_code == 404


@pytest.mark.parametrize("failure", [TimeoutError, RuntimeError])
async def test_partial_or_error(
    client: httpx.AsyncClient, failure: type[Exception]
) -> None:
    async def run(startup: str, emit: agent.Emit, model: agent.Model) -> None:
        emit("lead", FIRST)
        raise failure("private provider details")

    assert isinstance(agent.run, AsyncMock)
    agent.run.side_effect = run
    await client.post("/research", json=START)
    response = await client.get(f"/research/{SESSION}/events")
    first, last = events(response)
    assert first == ("lead", FIRST)
    saved = (await client.get(f"/research/{SESSION}")).json()
    assert saved["leads"] == [FIRST]
    if failure is TimeoutError:
        assert last == ("done", {"status": "partial"})
        assert saved["status"] == "partial"
    else:
        assert last[0] == "error" and "private" not in response.text
        assert saved["status"] == "failed"


async def test_live_subscribers_receive_lead_before_completion(
    client: httpx.AsyncClient,
) -> None:
    release = asyncio.Event()

    async def run(
        startup: str, emit: agent.Emit, model: agent.Model
    ) -> tuple[str, list[agent.Lead]]:
        assert model == agent.DEFAULT_MODEL
        emit("progress", {"message": "X unavailable"})
        emit("lead", FIRST)
        await release.wait()
        return "partial", []

    assert isinstance(agent.run, AsyncMock)
    agent.run.side_effect = run
    async with asyncio.timeout(2):
        await client.post("/research", json=START)
        stream = api.streams[SESSION]
        for _ in range(2):
            subscriber = api.events(stream)
            assert (await anext(subscriber)).data == {"message": "X unavailable"}
            assert (await anext(subscriber)).data == FIRST
        assert (await client.get(f"/research/{SESSION}")).json()["status"] == "running"
        release.set()
        assert events(await client.get(f"/research/{SESSION}/events"))[-1] == (
            "done",
            {"status": "partial"},
        )


async def test_late_researcher_cannot_append_after_error(
    client: httpx.AsyncClient,
) -> None:
    callbacks: list[agent.Emit] = []

    async def run(startup: str, emit: agent.Emit, model: agent.Model) -> None:
        callbacks.append(emit)
        raise ValueError("researcher failed")

    assert isinstance(agent.run, AsyncMock)
    agent.run.side_effect = run
    await client.post("/research", json=START)
    await asyncio.gather(*api.tasks)
    callbacks[0]("progress", QUERIES[0])
    callbacks[0]("lead", FIRST)
    assert [event.event for event in api.streams[SESSION].events] == ["error"]
    async with asyncio.timeout(1):
        response = await client.get(f"/research/{SESSION}/events")
    assert events(response)[0][0] == "error"
    assert (await client.get(f"/research/{SESSION}")).json()["leads"] == []


async def test_storage_failure_does_not_report_success(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        storage, "save_plan", AsyncMock(side_effect=httpx.ReadTimeout("private"))
    )
    await client.post("/research", json=START)
    response = await client.get(f"/research/{SESSION}/events")
    assert events(response)[-1][0] == "error" and "private" not in response.text
    assert (await client.get(f"/research/{SESSION}")).json()["status"] == "failed"


async def test_people_search_failure_keeps_the_run_done(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def run(
        startup: str, emit: agent.Emit, model: agent.Model
    ) -> tuple[str, list[agent.Lead]]:
        emit("progress", {"profile": PROFILE})
        emit("lead", FIRST)
        return "done", []

    assert isinstance(agent.run, AsyncMock)
    agent.run.side_effect = run
    failure = AsyncMock(side_effect=RuntimeError("private"))
    monkeypatch.setattr(api, "find_prospects", failure)
    await client.post("/research", json=START)
    response = await client.get(f"/research/{SESSION}/events")
    assert events(response)[-1] == ("done", {"status": "done"})
    assert ("lead", FIRST) in events(response) and "private" not in response.text


async def test_prospects_are_distinct_linkedin_people_with_a_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def person(slug: str, description: str = "Title: Owner | Company Name: Diner"):
        url = f"https://linkedin.com/in/{slug}"
        return {"name": slug, "url": url, "description": description}

    def handle(request: httpx.Request) -> httpx.Response:
        if "(Owner)" in json.loads(request.content)["objective"]:
            return httpx.Response(500)
        people = [
            {**person("bad"), "url": "javascript:alert(1)"},
            {**person("fake"), "url": "https://linkedin.com.evil.test/in/fake"},
            person("no-role", "Connection Count: 3"),
            person("a", "Follower Count: 2 | Title: Owner | Company Name: Freelance"),
            *(person(slug) for slug in "abcd"),
        ]
        return httpx.Response(200, json={"entities": people})

    original = httpx.AsyncClient
    monkeypatch.setenv("PARALLEL_API_KEY", "test")
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: original(**kw, transport=httpx.MockTransport(handle)),
    )
    found = await api.find_prospects(agent.Profile.model_validate(PROFILE))
    assert [(p["name"], p["headline"], p["segment_id"]) for p in found] == [
        ("a", "Owner", "manager"),
        ("b", "Owner · Diner", "manager"),
        ("c", "Owner · Diner", "manager"),
    ]


async def test_cors(client: httpx.AsyncClient) -> None:
    headers = {
        "Origin": "http://localhost:3000",
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type",
    }
    for origin in api.origins:
        headers["Origin"] = origin
        allowed = await client.options("/research", headers=headers)
        assert allowed.headers["access-control-allow-origin"] == origin
    headers["Origin"] = "https://other.example"
    denied = await client.options("/research", headers=headers)
    assert "access-control-allow-origin" not in denied.headers


async def test_malformed_final_write_terminates_stream(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        storage,
        "finish_session",
        AsyncMock(side_effect=json.JSONDecodeError("private", "", 0)),
    )
    await client.post("/research", json=START)
    async with asyncio.timeout(1):
        response = await client.get(f"/research/{SESSION}/events")
    assert events(response)[-1][0] == "error" and "private" not in response.text


async def test_capacity_includes_pending_inserts(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    release = asyncio.Event()
    started = asyncio.Event()

    async def create(description: str, model: str) -> str:
        started.set()
        await release.wait()
        raise httpx.ConnectError("private")

    monkeypatch.setattr(storage, "create_session", create)
    async with asyncio.timeout(2):
        pending = [
            asyncio.create_task(client.post("/research", json=START)) for _ in range(3)
        ]
        await started.wait()
        assert (await client.post("/research", json=START)).status_code == 429
        release.set()
        for response in await asyncio.gather(*pending):
            assert response.status_code == 503 and "private" not in response.text
        assert (await client.post("/research", json=START)).status_code == 503


async def test_health_and_concurrent_sse_subscribers(
    client: httpx.AsyncClient,
) -> None:
    assert (await client.get("/health")).json() == {"ok": True}
    stream = api.Stream()
    sub_a = api.events(stream)
    sub_b = api.events(stream)
    wait_a = asyncio.create_task(anext(sub_a))
    wait_b = asyncio.create_task(anext(sub_b))
    await asyncio.sleep(0)
    stream.emit("lead", FIRST)
    event_a, event_b = await asyncio.wait_for(asyncio.gather(wait_a, wait_b), timeout=1)
    assert event_a.data == FIRST and event_b.data == FIRST
    stream.emit("done", {"status": "done"})
    assert (await anext(sub_a)).event == "done"
    assert (await anext(sub_b)).event == "done"
