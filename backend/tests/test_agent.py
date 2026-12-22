import asyncio
import json
from datetime import date, timedelta

import httpx

from agent import DEFAULT_MODEL, Evidence, Page, Query, Research, build_agent, score

URL = "https://www.reddit.com/r/x/comments/1ab"
MATCH = Evidence(
    signal="problem_matches", quote="I lose *three hours* a week to scheduling"
)


def research(handler=lambda _: httpx.Response(500)) -> Research:
    http = httpx.AsyncClient(
        base_url="https://api.test", transport=httpx.MockTransport(handler)
    )
    r = Research(http, lambda *_: None)
    r.pages[URL] = Page(
        url=URL, full_content="Help! I lose three hours\na week to scheduling."
    )
    return r


def save(r: Research, evidence: list[Evidence]) -> str:
    return asyncio.run(r.save_lead(URL, None, "scheduling", evidence, "hi"))


def test_score_counts_each_signal_once_and_unknown_date_as_zero():
    assert score([MATCH, MATCH], None) == 25
    assert score([MATCH], date.today() - timedelta(days=90)) == 35
    assert score([MATCH], date.today() - timedelta(days=91)) == 25


def test_real_quote_saves_once():
    r = research()
    assert save(r, [MATCH]) == "Saved with score 25."
    assert save(r, [MATCH]).startswith("Rejected")
    assert len(r.leads) == 1


def test_invented_or_empty_quote_is_rejected():
    r = research()
    for quote in ("I would pay $500 for this tool", "", "***"):
        assert save(
            r, [MATCH, Evidence(signal="fits_profile", quote=quote)]
        ).startswith("Rejected")
    assert not r.leads


def test_one_failed_search_keeps_the_others_and_limits_hold():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        keywords = json.loads(request.content)["search_queries"][0]
        calls.append(keywords)
        if keywords == "q0":
            return httpx.Response(500)
        return httpx.Response(200, json={"results": [{"url": f"https://{keywords}"}]})

    async def go() -> list[str]:
        r = research(handler)
        queries = [Query(objective="o", keywords=f"q{i}") for i in range(6)]
        return [await r.search_web(queries) for _ in range(5)]

    first, *_, last = asyncio.run(go())
    assert [p["url"] for p in json.loads(first)] == ["https://q1"]
    assert last.startswith("Search limit")
    assert len(calls) == 8


def test_reddit_variants_merge_keep_the_date_and_survive_a_slow_page():
    variants = [
        {"url": f"{URL}/slug?sort=new"},
        {"url": f"{URL}/slug/c0mment", "publish_date": "2026-09-04"},
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if "search" in request.url.path:
            return httpx.Response(200, json={"results": variants})
        url = json.loads(request.content)["urls"][0]
        if "slow" in url:
            raise httpx.ReadTimeout("slow")
        return httpx.Response(200, json={"results": [{"url": url}]})

    async def go() -> tuple[str, Research]:
        r = research(handler)
        r.pages.clear()
        found = await r.search_web([Query(objective="o", keywords="q")])
        await r.extract_pages(["https://slow.test", variants[0]["url"]])
        return found, r

    found, r = asyncio.run(go())
    assert [p["url"] for p in json.loads(found)] == [variants[0]["url"]]
    assert list(r.pages) == [URL]
    assert r.pages[URL].publish_date == date(2026, 9, 4)


def test_agent_only_has_our_tools(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    agent = build_agent(research(), DEFAULT_MODEL)
    tools = set(agent.nodes["tools"].bound.tools_by_name)
    assert tools == {"save_plan", "task", "read_file"}
