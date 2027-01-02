import asyncio
import json
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

import agent
import api
import people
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
    monkeypatch.delenv("FIRST10_TREG_TOKEN", raising=False)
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
    assert response.json() == {"id": SESSION}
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


def test_location_is_separate_from_role_start_and_inference() -> None:
    inferred = "Inferred Location: Leicester, England, United Kingdom GB  England City of Leicester"
    assert api.details(inferred) == {
        "inferred_location": "Leicester, England, United Kingdom"
    }
    assert api.details(f"Location: Pune, India | {inferred}") == {
        "location": "Pune, India"
    }
    assert api.details(
        f"Position: Diner Owner  2025-02-01 Sheffield, England | {inferred}"
    ) == {"since": "2025-02", "location": "Sheffield, England"}
    assert api.details(f"Position: Diner Owner  2025-02-01 | {inferred}") == {
        "since": "2025-02",
        "inferred_location": "Leicester, England, United Kingdom",
    }
    assert (
        api.details(
            "Company Location: Ohio | Position: Owner 2024-18-10 | Location: Unknown"
        )
        == {}
    )


@pytest.mark.parametrize("access", ["", "Bearer wrong"])
async def test_public_research_cannot_enable_lookup(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, access: str
) -> None:
    monkeypatch.setenv("FIRST10_TREG_TOKEN", "test-only")
    monkeypatch.setenv("FIRST10_LOOKUP_ACCESS", "private-test")
    created = await client.post(
        "/research", json=START, headers={"Authorization": access}
    )
    assert created.json() == {"id": SESSION}
    assert not api.streams[SESSION].owner_key
    await asyncio.gather(*api.tasks)


async def test_private_lookup_only_for_returned_people(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FIRST10_TREG_TOKEN", "test-only")
    prospect = {**PROSPECT, "company": "Diner"}
    monkeypatch.setattr(api, "find_prospects", AsyncMock(return_value=[prospect]))

    async def run(startup: str, emit: agent.Emit, model: agent.Model):
        emit("progress", {"profile": PROFILE})
        return "done", []

    monkeypatch.setattr(agent, "run", run)
    lookup = AsyncMock(side_effect=[httpx.ReadTimeout("timeout"), "jane@diner.test"])
    monkeypatch.setattr(people, "prospect_email", lookup)
    monkeypatch.setenv("FIRST10_LOOKUP_ACCESS", "private-test")
    created = await client.post(
        "/research", json=START, headers={"Authorization": "Bearer private-test"}
    )
    key = created.json()["owner_key"]
    assert "no-store" in created.headers["cache-control"]
    await asyncio.gather(*api.tasks)
    run_url = f"/research/{SESSION}"
    url = run_url + "/email"
    body = {"url": PROSPECT["url"]}
    headers = {"Authorization": f"Bearer {key}"}
    assert (await client.post(url, json=body)).status_code == 403
    assert (
        await client.post(url, json=body, headers={"Authorization": "Bearer wrong"})
    ).status_code == 403
    assert (
        await client.post(
            url, json={"url": "https://linkedin.com/in/other"}, headers=headers
        )
    ).status_code == 404
    lookup.assert_not_called()
    assert (await client.post(url, json=body, headers=headers)).status_code == 503
    for _ in range(2):
        response = await client.post(url, json=body, headers=headers)
        assert response.json() == {"email": "jane@diner.test"}
        assert "no-store" in response.headers["cache-control"]
    assert lookup.call_count == 2
    assert lookup.call_args_list[0] == lookup.call_args_list[1]
    for path in ("", "/events"):
        public = await client.get(run_url + path)
        assert key not in public.text and "jane@diner.test" not in public.text
    api.streams.clear()
    assert (await client.post(url, json=body, headers=headers)).status_code == 404


async def test_work_email_requires_verified_name_and_employer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    position = api.details("Title: Owner | Position: Diner Owner  2024-02-01 Paris")
    assert position["company"] == "Diner"
    assert "company" not in api.details(
        "Title: Owner | Position: Diner Manager  2024-02-01 Paris"
    )
    identity = people.Identity("Jane Doe", "Diner", None)
    profile = "https://linkedin.com/in/example"
    match = {
        "email": "jane@diner.com",
        "verified": True,
        "first_name": "Jane",
        "last_name": "Doe",
    }
    result: dict[str, object] = {"output": match}

    def handle(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://treg.to/call/treg.people.email.find:free"
        assert request.extensions["timeout"]["read"] == 30
        assert request.headers["Idempotency-Key"] == "retry-id"
        assert json.loads(request.content) == {"linkedin_url": profile}
        return httpx.Response(200, json=result)

    original = httpx.AsyncClient
    monkeypatch.setenv("FIRST10_TREG_TOKEN", "test-only")
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: original(transport=httpx.MockTransport(handle), **kw),
    )
    assert (
        await people.prospect_email(identity, profile, "retry-id") == "jane@diner.com"
    )
    for patch in (
        {"verified": False},
        {"verified": None},
        {"first_name": "Janet"},
        {"email": "jane@old.com"},
        {"email": "jane@diner.other.com"},
    ):
        result["output"] = {**match, **patch}
        assert await people.prospect_email(identity, profile, "retry-id") is None
    result.update(output=match, _treg={"verification": {"verdict": "catch_all"}})
    assert await people.prospect_email(identity, profile, "retry-id") is None
    result.update(_treg={"verification": None})
    assert await people.prospect_email(identity, profile, "retry-id") is None
    for checked in (False, "false", "true", None, 0, 1):
        result.update(_treg={"verification": {"verdict": "valid", "checked": checked}})
        assert await people.prospect_email(identity, profile, "retry-id") is None
    result.update(_treg={"verification": {"verdict": "valid", "checked": True}})
    assert await people.prospect_email(identity, profile, "retry-id") == "jane@diner.com"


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
            person("generic", "Title: Freelance"),
            person("generic-two", "Title: Self-Employed | Company Name: Freelance"),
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
