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
    legacy = {
        "score": 25,
        "source_url": "https://example.invalid/1",
        "evidence": [{"signal": "problem_matches", "quote": "fixture"}],
    }
    upper = {**legacy, "score": 90, "source_url": "https://example.invalid/Z?id=1"}
    lower = {**upper, "source_url": "https://example.invalid/a?id=2"}
    metadata = {"segment_id": None, "score_breakdown": {"mode": "partial"}}
    packed = {**upper, "evidence": {"evidence": legacy["evidence"], **metadata}}
    session = {"id": "one", "leads": [legacy, lower, packed]}

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/rest/v1/research_sessions"
        params = request.url.params
        assert params["select"] == "*,leads(*)"
        return httpx.Response(200, json=[session] if params["id"] == "eq.one" else [])

    mock_api(monkeypatch, handle)
    assert asyncio.run(storage.get_session("one")) == {
        "id": "one",
        "leads": [{**upper, **metadata}, lower, legacy],
    }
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


@pytest.mark.parametrize(
    ("mode", "segment_id", "semantic", "score"),
    [("full", "s1", 70, 73), ("partial", None, None, 74), ("full", None, 0, 52)],
)
def test_segment_replay(
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    segment_id: str | None,
    semantic: int | None,
    score: int,
) -> None:
    profile = {
        "problem_statement": "fixture",
        "segments": [{"id": "s1", "communities": ["forum"], "vocabulary": ["term"]}],
    }
    plan = {"queries": [{"site": "forum", "search": "term", "segment_id": "s1"}]}
    weights = (0.5, 0.3, 0.2) if mode == "full" else (5 / 7, 0, 2 / 7)
    lead = {
        "source_url": "https://example.invalid/post",
        "score": score,
        "evidence": [{"signal": "problem_matches", "quote": "fixture"}],
        "segment_id": segment_id,
        "score_breakdown": {
            "mode": mode,
            "explicit": 80,
            "semantic": semantic,
            "context": 60,
            "weights": dict(
                zip(("explicit", "semantic", "context"), weights, strict=True)
            ),
            "embedding_model": "test-model" if mode == "full" else None,
        },
        "contact": {"handle": "jdoe", "display_name": "Jane Doe"},
    }
    session: dict[str, object] = {"id": "one", "status": "partial"}

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "PATCH":
            session.update(json.loads(request.content))
            return httpx.Response(200, json=[{"id": "one"}])
        if request.method == "POST":
            row = json.loads(request.content)
            assert set(row) == {"session_id", "source_url", "score", "evidence"}
            assert row["evidence"] == {
                k: lead[k]
                for k in ("evidence", "segment_id", "score_breakdown", "contact")
            }
            session["leads"] = [row]
            return httpx.Response(201)
        return httpx.Response(200, json=[session])

    mock_api(monkeypatch, handle)
    asyncio.run(storage.save_plan("one", profile, plan))
    asyncio.run(storage.save_lead("one", lead))
    assert asyncio.run(storage.get_session("one")) == {
        "id": "one",
        "status": "partial",
        "customer_profile": profile,
        "research_plan": plan,
        "leads": [{**lead, "session_id": "one"}],
    }


def test_reuses_pooled_client_within_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created = 0

    def factory() -> httpx.AsyncClient:
        nonlocal created
        created += 1
        return httpx.AsyncClient(
            base_url="https://storage.test/rest/v1/",
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=[])),
        )

    monkeypatch.setattr(storage, "_client", factory)

    async def go() -> None:
        await storage.get_session("one")
        await storage.get_session("two")
        await storage.close()

    asyncio.run(go())
    assert created == 1
