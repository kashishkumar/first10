import asyncio
import os
import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

import httpx

_pool: tuple[asyncio.AbstractEventLoop, httpx.AsyncClient] | None = None


def _get_client() -> httpx.AsyncClient:
    global _pool
    loop = asyncio.get_running_loop()
    if _pool is not None:
        pool_loop, client = _pool
        if pool_loop is loop and not client.is_closed:
            return client
    client = httpx.AsyncClient(timeout=8)
    _pool = (loop, client)
    return client


@dataclass(frozen=True, slots=True)
class XPost:
    id: str
    author: str
    url: str
    text: str
    published_at: date
    user: dict[str, object] | None = field(default=None, compare=False)


def _posts(data: object) -> list[XPost] | None:
    if not isinstance(data, dict):
        return None
    rows = data.get("data")
    meta = data.get("meta")
    if not isinstance(rows, list):
        if (
            rows is None
            and isinstance(meta, dict)
            and meta.get("result_count") == 0
            and not data.get("errors")
        ):
            return []
        return None
    if not rows and data.get("errors"):
        return None

    includes = data.get("includes")
    users = includes.get("users") if isinstance(includes, dict) else None
    if not isinstance(users, list):
        return []
    authors = {
        user["id"]: user
        for user in users
        if isinstance(user, dict)
        and isinstance(user.get("id"), str)
        and user["id"]
        and isinstance(user.get("username"), str)
        and re.fullmatch(r"[A-Za-z0-9_]{1,15}", user["username"])
    }
    posts: dict[str, XPost] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        post_id, author_id = row.get("id"), row.get("author_id")
        text, created = row.get("text"), row.get("created_at")
        if not (
            isinstance(post_id, str)
            and re.fullmatch(r"[0-9]+", post_id)
            and post_id not in posts
            and isinstance(author_id, str)
            and author_id in authors
            and isinstance(text, str)
            and text.strip()
            and isinstance(created, str)
        ):
            continue
        refs = row.get("referenced_tweets", [])
        if not isinstance(refs, list) or any(
            isinstance(ref, dict) and ref.get("type") == "retweeted" for ref in refs
        ):
            continue
        try:
            timestamp = datetime.fromisoformat(created)
            if timestamp.tzinfo is None:
                continue
            published = timestamp.astimezone(UTC).date()
        except (ValueError, OverflowError):
            continue
        author = authors[author_id]["username"]
        url = f"https://x.com/{author}/status/{post_id}"
        posts[post_id] = XPost(
            post_id, author, url, text, published, authors[author_id]
        )
    return list(posts.values())


async def search_x(query: str) -> list[XPost] | None:
    """Return usable posts from the last seven days, or None if X is unavailable."""
    key = os.getenv("COMPOSIO_API_KEY", "").strip()
    account = os.getenv("COMPOSIO_X_CONNECTED_ACCOUNT_ID", "").strip()
    if not key or not account:
        return None

    # Recent search defaults to the full seven-day window.
    try:
        response = await _get_client().post(
            "https://backend.composio.dev/api/v3.1/tools/execute/TWITTER_RECENT_SEARCH",
            headers={"x-api-key": key},
            json={
                "connected_account_id": account,
                "user_id": "first10",
                "arguments": {
                    "query": f"({query}) -is:retweet",
                    "max_results": 10,
                    "tweet_fields": [
                        "author_id",
                        "created_at",
                        "referenced_tweets",
                    ],
                    "expansions": ["author_id"],
                    # X always returns id, name and username.
                    "user_fields": ["description", "entities", "url"],
                },
            },
        )
        response.raise_for_status()
        result = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    if not isinstance(result, dict) or result.get("successful") is not True:
        return None
    return _posts(result.get("data"))
