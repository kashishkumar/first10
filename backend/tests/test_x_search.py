import asyncio
from datetime import date
from unittest.mock import patch

import httpx
import pytest

from x_search import XPost, search_x

POST = {
    "author_id": "7",
    "id": "123",
    "created_at": "2026-12-21T23:53:43.000Z",
    "text": "My own words",
}
USERS = [{"id": "8", "username": "other"}, {"id": "7", "username": "writer"}]


@pytest.fixture(autouse=True)
def configure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COMPOSIO_API_KEY", "test-key")
    monkeypatch.setenv("COMPOSIO_X_CONNECTED_ACCOUNT_ID", "test-account")


def search(data: object) -> list[XPost] | None:
    response = httpx.Response(
        200,
        json={"successful": True, "data": data},
        request=httpx.Request("POST", "https://example.org"),
    )
    with patch("httpx.AsyncClient.post", return_value=response) as post:
        result = asyncio.run(search_x("one OR two"))
        post.assert_awaited_once_with(
            "https://backend.composio.dev/api/v3.1/tools/execute/TWITTER_RECENT_SEARCH",
            headers={"x-api-key": "test-key"},
            json={
                "connected_account_id": "test-account",
                "user_id": "first10",
                "arguments": {
                    "query": "(one OR two) -is:retweet",
                    "max_results": 10,
                    "tweet_fields": ["author_id", "created_at", "referenced_tweets"],
                    "expansions": ["author_id"],
                    "user_fields": ["description", "entities", "url"],
                },
            },
        )
    return result


def test_quote_uses_only_top_level_text_and_deduplicates() -> None:
    quote = POST | {"referenced_tweets": [{"type": "quoted", "id": "456"}]}
    includes = {
        "users": USERS,
        "tweets": [{"id": "456", "text": "Someone else's words"}],
    }
    posts = search({"data": [quote, POST], "includes": includes})
    assert posts and posts[0].user == USERS[1]
    assert posts == [
        XPost(
            "123",
            "writer",
            "https://x.com/writer/status/123",
            "My own words",
            date(2026, 12, 21),
        )
    ]


def test_skip_incomplete_posts_and_reposts() -> None:
    rows = [{k: v for k, v in POST.items() if k != field} for field in POST]
    rows.extend(
        [
            POST | change
            for change in [
                {"text": "  "},
                {"author_id": "9"},
                {"id": "123/456"},
                {"created_at": "bad"},
                {"referenced_tweets": [{"type": "retweeted", "id": "456"}]},
            ]
        ]
    )
    assert search({"data": rows, "includes": {"users": USERS}}) == []
    assert search({"data": [POST]}) == []
    assert search({"data": [POST], "includes": {"users": [{"id": "7"}]}}) == []


def test_zero_hits() -> None:
    assert search({"meta": {"result_count": 0}}) == []
    assert search({"data": []}) == []


@pytest.mark.parametrize("payload", [None, {}, {"data": "bad"}, {"errors": ["denied"]}])
def test_malformed_or_failed_search(payload: object) -> None:
    assert search(payload) is None


@pytest.mark.parametrize(
    "setting", ["COMPOSIO_API_KEY", "COMPOSIO_X_CONNECTED_ACCOUNT_ID"]
)
def test_missing_setting(monkeypatch: pytest.MonkeyPatch, setting: str) -> None:
    monkeypatch.delenv(setting)
    with patch("httpx.AsyncClient.post") as post:
        assert asyncio.run(search_x("test")) is None
        post.assert_not_called()


def test_request_failures() -> None:
    request = httpx.Request("POST", "https://example.org")
    with patch(
        "httpx.AsyncClient.post",
        side_effect=[
            httpx.ReadTimeout("timeout"),
            httpx.Response(503, request=request),
            httpx.Response(
                200, json={"successful": False, "data": {"data": []}}, request=request
            ),
            httpx.Response(200, content=b"invalid", request=request),
        ],
    ):
        for _ in range(4):
            assert asyncio.run(search_x("test")) is None
