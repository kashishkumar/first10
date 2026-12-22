import asyncio
import json
from collections.abc import Callable

import httpx
import pytest

import storage


def mock_api(
    monkeypatch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response]
) -> None:
    monkeypatch.setattr(
        storage,
        "_client",
        lambda: httpx.AsyncClient(
            base_url="https://storage.test/rest/v1/",
            transport=httpx.MockTransport(handler),
        ),
    )


def test_replay(monkeypatch: pytest.MonkeyPatch) -> None:
    session = {"id": "one", "leads": [{"score": 90}, {"score": 25}]}

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/rest/v1/research_sessions"
        params = request.url.params
        assert params["select"] == "*,leads(*)"
        assert params["leads.order"].startswith("score.desc")
        return httpx.Response(200, json=[session] if params["id"] == "eq.one" else [])

    mock_api(monkeypatch, handle)
    assert asyncio.run(storage.get_session("one")) == session
    assert asyncio.run(storage.get_session("missing")) is None


def test_duplicate_writes_keep_first_lead_per_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows: dict[tuple[str, str], int] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST" and request.url.path == "/rest/v1/leads"
        assert request.url.params["on_conflict"] == "session_id,source_url"
        assert request.headers["Prefer"] == "resolution=ignore-duplicates"
        row = json.loads(request.content)
        rows.setdefault((row["session_id"], row["source_url"]), row["score"])
        return httpx.Response(201)

    mock_api(monkeypatch, handle)
    lead = {
        "source_url": "https://example.invalid/test",
        "score": 70,
        "session_id": "wrong",
    }
    asyncio.run(storage.save_lead("one", lead))
    asyncio.run(storage.save_lead("one", {**lead, "score": 90}))
    asyncio.run(storage.save_lead("two", lead))
    assert rows == {("one", lead["source_url"]): 70, ("two", lead["source_url"]): 70}


def test_missing_update_and_database_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_api(monkeypatch, lambda _: httpx.Response(200, json=[]))
    with pytest.raises(LookupError):
        asyncio.run(storage.finish_session("missing", "failed"))
    mock_api(monkeypatch, lambda _: httpx.Response(403))
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(storage.get_session("one"))


def test_session_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    writes: list[dict[str, object]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/rest/v1/research_sessions"
        assert request.headers["Prefer"] == "return=representation"
        if writes:
            assert request.method == "PATCH"
            assert request.url.params["id"] == "eq.one"
        else:
            assert request.method == "POST"
        writes.append(json.loads(request.content))
        return httpx.Response(200, json=[{"id": "one"}])

    mock_api(monkeypatch, handle)
    profile = {"pains": ["fixture"]}
    plan = [{"queries": ["test"]}]
    session_id = asyncio.run(storage.create_session("idea", "model"))
    assert session_id == "one"
    asyncio.run(storage.save_plan(session_id, profile, plan))
    asyncio.run(storage.finish_session(session_id, "partial"))
    assert writes == [
        {"startup_description": "idea", "model": "model"},
        {"customer_profile": profile, "research_plan": plan},
        {"status": "partial"},
    ]
