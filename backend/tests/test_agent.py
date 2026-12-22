import asyncio
import json
import sys
from collections import Counter
from datetime import date, timedelta
from itertools import count
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.prebuilt import ToolNode

import agent
import people
from agent import (
    DEFAULT_MODEL,
    Evidence,
    Page,
    Plan,
    Post,
    Research,
    Verdict,
    build_agent,
    canonical,
    isolate,
    rank,
    score,
    similarity,
    verify,
)

URL = "https://www.reddit.com/r/x/comments/1ab"
QUOTE = "I lose three hours a week to scheduling"
MATCH = Evidence(signal="problem_matches", quote=QUOTE)
VERDICT = Verdict(
    pain_point="scheduling",
    evidence=[MATCH, MATCH],
    suggested_message="How do you manage those three hours of scheduling today?",
)


def reddit(body: str, footer: str = "Read more Share") -> str:
    return f"[u/pat](https://www.reddit.com/user/pat/)\n\n# Shift swaps\n\n{body}\n{footer}"


def plan() -> Plan:
    return Plan.model_validate(
        {
            "profile": {
                "problem_statement": "Shifts get missed",
                "segments": [
                    {
                        "id": seg,
                        "label": seg,
                        "buyer": "owner",
                        "user": "manager",
                        "pain": "shifts",
                        "workaround": "text",
                        "vocabulary": ["swap"],
                        "communities": ["reddit.com"],
                    }
                    for seg in ("owner", "worker")
                ],
            },
            "x_queries": [
                {"segment_id": "worker", "search": q} for q in ("one", "two", "extra")
            ],
            "web": [
                {
                    "name": name,
                    "reason": "relevant",
                    "queries": [
                        {"segment_id": "owner", "search": q}
                        for q in ("one", "two", "extra")
                    ],
                }
                for name in (
                    "reddit.com/r/a",
                    "reddit.com/r/A",
                    "reddit.com/r/b",
                    "reddit.com/r/c",
                    "github.com",
                )
            ],
            "skipped": [{"name": "blog", "reason": "marketing"}],
        }
    )


def test_full_and_partial_scoring():
    assert score(80, 70, 60) == 73
    assert score(80, None, 60) == 74
    assert score(80, 0, 60) == 52
    assert score(0, 15, 0) == 5
    assert score(100, 100, 100) == 100


def test_counts_each_signal_once_and_dates_are_bounded():
    post = Post(url=URL, author="pat", text=QUOTE, published_at=None)
    verdict = Verdict(
        pain_point="shifts",
        segment_id="owner",
        suggested_message=VERDICT.suggested_message,
        evidence=[
            Evidence(signal=s, quote=QUOTE)
            for s in (
                *agent.EXPLICIT,
                *agent.CONTEXT,
                "problem_matches",
                "urgency",
                "asks_for_solution",
            )
        ],
    )
    assert rank(post, verdict, None).score_breakdown.explicit == 85
    for age, expected in [(90, 100), (91, 85), (-1, 85), (0, 100)]:
        post.published_at = date.today() - timedelta(days=age)
        lead = rank(post, verdict, 0)
        assert lead.score_breakdown.explicit == expected
        assert lead.score_breakdown.context == 100
        assert lead.score_breakdown.mode == "full"
        assert lead.score_breakdown.embedding_model == agent.EMBEDDING_MODEL
        assert lead.score_breakdown.semantic == 0
    fallback = rank(post, verdict, None).score_breakdown
    assert fallback.mode == "partial" and fallback.semantic is None
    assert fallback.weights == {"explicit": 5 / 7, "semantic": 0, "context": 2 / 7}
    assert fallback.embedding_model is None


def test_quote_must_be_in_author_text_and_duplicate_signal_is_removed():
    post = isolate(
        Page(
            url=URL,
            full_content=reddit(
                QUOTE.replace(" a week", "\na week"), "Share\n\nPublic"
            ),
        )
    )
    assert post and post.author == "pat"
    lead = verify(post, VERDICT)
    assert lead and lead.evidence == [MATCH]
    for quote in (
        "I would pay $500 for this tool",
        "",
        "***",
        QUOTE.lower(),
        "I lose three hours",
    ):
        bad = Evidence(signal="segment_fit", quote=quote)
        assert verify(post, VERDICT.model_copy(update={"evidence": [bad]})) is None
        if quote != "I lose three hours":
            assert (
                verify(post, VERDICT.model_copy(update={"evidence": [MATCH, bad]}))
                is None
            )


@pytest.mark.parametrize(
    "text",
    [
        reddit(
            "How do you handle swaps?", "Read more Share\n# Comments Section\n" + QUOTE
        ),
        reddit("Help with swaps\n> " + QUOTE),
        reddit("Help with swaps", "Read more Share [Ad](url) " + QUOTE),
        reddit(QUOTE, ""),
        "# Comments Section\n" + reddit(QUOTE),
        QUOTE,
    ],
)
def test_replies_ads_and_unattributable_pages_cannot_supply_a_quote(text):
    post = isolate(Page(url=URL, full_content=text))
    assert post is None or verify(post, VERDICT) is None


@pytest.mark.parametrize(
    "status",
    [
        "[Closed]",
        "Solved!",
        "Request is closed",
        "Edit: resolved",
        "Sponsored",
        "Use my promo code",
        "[Ad]",
    ],
)
def test_closed_solved_and_promotional_posts_are_rejected(status):
    post = Post(url=URL, author="pat", text=f"{status} {QUOTE}", published_at=None)
    assert verify(post, VERDICT) is None


@pytest.mark.parametrize(
    ("url", "body"),
    [
        (
            "https://github.com/org/repo/discussions/1",
            "- Status: Open\n- Author: pat\n---\nNeed help\n## Comments\n" + QUOTE,
        ),
        (
            "https://github.com/org/repo/issues/1",
            "Title\nOpen\n## Description\n[@pat](https://github.com/pat)\nIssue body actions\nNeed help\n## Activity\n"
            + QUOTE,
        ),
        (
            "https://www.agingcare.com/questions/q.htm",
            "\npat Asked yesterday\n[# Help](https://www.agingcare.com/questions/q.htm)\nFollow\nUnfollow\nShare\nNeed help\n\nPost Answer\n"
            + QUOTE,
        ),
        (
            "https://news.ycombinator.com/item?id=1",
            "2 points by [pat](https://news.ycombinator.com/user?id=pat) |\n| | |Need help |\n  \n| |[](https://news.ycombinator.com/vote?id=2)"
            + QUOTE,
        ),
    ],
)
def test_site_boundaries(url, body):
    post = isolate(Page(url=url, full_content=body))
    assert (
        post
        and post.author == "pat"
        and "Need help" in post.text
        and QUOTE not in post.text
    )


def test_canonical_keys_ignore_comment_links_and_x_aliases():
    assert canonical(URL) == canonical(URL + "/title/comment?sort=new")
    assert canonical("https://x.com/user/status/12?s=3") == canonical(
        "https://mobile.twitter.com/other/status/12/photo/1"
    )
    assert canonical("https://news.ycombinator.com/item?id=1") != canonical(
        "https://news.ycombinator.com/item?id=2"
    )


def test_agent_only_has_our_tools(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    r = Research(httpx.AsyncClient(), lambda *_: None, DEFAULT_MODEL, "idea")
    planner = build_agent(r, DEFAULT_MODEL)
    node = planner.nodes["tools"].bound
    assert isinstance(node, ToolNode)
    assert set(node.tools_by_name) == {"save_plan", "read_file", "task"}


def x_hits():
    return [
        SimpleNamespace(
            id=str(i),
            author="pat",
            url=f"https://x.com/pat/status/{i}",
            text=QUOTE,
            published_at=date.today(),
            user={"username": "pat", "name": "Pat Lee", "url": "https://acme.com"},
        )
        for i in (1, 1, 2, 3, 4)
    ]


def web_result(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    if "search_queries" in body:
        sub = body["search_queries"][0].split()[0]
        root = f"https://www.reddit.com/{sub}/comments/{sub[-1]}"
        rows = [
            {"url": "https://twitter.com/pat/status/1"},
            {"url": root + "1/slug?sort=new"},
            {"url": root + "1/slug/comment", "publish_date": "2026-09-04"},
            *[{"url": f"{root}{i}"} for i in range(2, 6)],
        ]
    else:
        rows = [{"url": url, "full_content": reddit(QUOTE)} for url in body["urls"]]
    return httpx.Response(200, json={"results": rows})


def simulate(
    monkeypatch,
    x_search,
    handler,
    events,
    *,
    embedding=None,
    failed_worker=None,
    assignments=agent.SLOTS,
):
    """Use real Deep Agents and its actual task tool. Stub only model/provider I/O."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "fixture")
    monkeypatch.setenv("PARALLEL_API_KEY", "fixture")
    monkeypatch.setitem(sys.modules, "x_search", SimpleNamespace(search_x=x_search))
    monkeypatch.setattr(agent, "embed", embedding or AsyncMock(return_value=[1.0, 0.0]))
    ids = count()

    async def respond(self, messages, **kwargs):
        tools = {t["function"]["name"] for t in kwargs["tools"]}
        last = messages[-1]
        calls = []

        def call(tool_name, **args):
            calls.append(
                {
                    "name": tool_name,
                    "args": args,
                    "id": str(next(ids)),
                    "type": "tool_call",
                }
            )

        if "task" in tools:
            assert tools == {"task", "save_plan"}
            if not isinstance(last, ToolMessage):
                call("save_plan", plan=plan().model_dump())
            elif last.name == "task" and assignments == agent.SLOTS:
                pytest.fail("planner should finish when delegated sources finish")
            elif last.name == "save_plan":
                for name in assignments:
                    call("task", subagent_type=name, description=f"Research {name}")
        else:
            assert tools == {"search_web", "extract_pages", "save_lead"}
            if not isinstance(last, ToolMessage):
                if failed_worker and failed_worker in last.content:
                    raise agent.NoResponseError("private error details")
                call("search_web")
            elif last.name == "search_web":
                candidates = json.loads(last.text)["candidates"]
                if candidates:
                    call("extract_pages", ids=[p["id"] for p in candidates])
            elif last.name == "extract_pages":
                for post in json.loads(last.text):
                    call(
                        "save_lead",
                        candidate_id=post["id"],
                        verdict=VERDICT.model_dump(),
                    )
            elif last.name == "save_lead":
                pytest.fail("researcher should finish after saving leads")
        message = AIMessage(content="" if calls else "Done", tool_calls=calls)
        return ChatResult(generations=[ChatGeneration(message=message)])

    monkeypatch.setattr(agent.ChatOpenRouter, "_agenerate", respond)
    factory = httpx.AsyncClient
    monkeypatch.setattr(
        agent.httpx,
        "AsyncClient",
        lambda **kwargs: factory(**kwargs, transport=httpx.MockTransport(handler)),
    )
    return asyncio.run(agent.run("startup", lambda k, d: events.append((k, d))))


def test_limits_concurrent_sources_and_x_reuse(monkeypatch, caplog):
    caplog.set_level("INFO", logger="first10.delegation")
    events = []
    started = asyncio.Event()
    queries = []
    reads = []

    async def x_search(query):
        queries.append("x")
        if len(queries) == 8:
            started.set()
        await started.wait()
        return x_hits()

    async def handler(request):
        data = json.loads(request.content)
        if "urls" in data:
            reads.extend(data["urls"])
        else:
            queries.append(data["search_queries"][0].split()[0])
            if len(queries) == 8:
                started.set()
            await started.wait()
        return web_result(request)

    monkeypatch.setattr(agent, "TIMEOUT_S", 3)
    status, leads = simulate(monkeypatch, x_search, handler, events)
    assert status == "done"
    assert Counter(queries) == {"r/A": 2, "r/b": 2, "r/c": 2, "x": 2}
    assert len(reads) == len(set(reads)) == 9
    assert all("reddit.com" in u for u in reads)
    assert "active=4" in caplog.text
    for name in agent.SLOTS:
        assert caplog.text.count(name + " search_web") == 1
        assert caplog.text.count(name + " extract_pages") == 1
        assert name + " save_lead" in caplog.text
    assert isinstance(agent.embed, AsyncMock)
    embedded = [call.args[0] for call in agent.embed.await_args_list]
    assert embedded.count("Shifts get missed") == 1
    assert set(embedded) == {"Shifts get missed", QUOTE, "Shift swaps\n\n" + QUOTE}
    assert 11 <= len(embedded) <= 13
    assert {d["segment_id"] for _, d in events if "search" in d} == {"owner", "worker"}
    assert all(l.segment_id is None for l in leads)
    assert all("vector" not in json.dumps(d) for _, d in events)
    assert any(p.published_at == date(2026, 9, 4) for p in leads)
    assert len(leads) == sum(kind == "lead" for kind, _ in events) == 10
    assert leads == sorted(leads, key=lambda lead: (-lead.score, lead.source_url))
    assert sum(k == "source" and d["chosen"] for k, d in events) == 4
    assert all(
        set(d) == {"name", "chosen", "reason"} for k, d in events if k == "source"
    )


@pytest.mark.parametrize(
    ("hits", "message", "expected"),
    [(None, "X unavailable", "partial"), ([], "X returned no results", "done")],
)
def test_x_outage_vs_no_hits_preserves_web(monkeypatch, hits, message, expected):
    events = []
    status, leads = simulate(
        monkeypatch, AsyncMock(return_value=hits), web_result, events
    )
    assert status == expected and len(leads) == 9
    assert ("progress", {"message": message}) in events


def test_web_failure_keeps_x(monkeypatch):
    events = []
    status, leads = simulate(
        monkeypatch,
        AsyncMock(return_value=x_hits()),
        lambda _: httpx.Response(503),
        events,
    )
    assert status == "partial" and len(leads) == 3
    assert all(lead.source == "x.com" and lead.author == "pat" for lead in leads)


def test_timeout_preserves_streamed_leads(monkeypatch):
    events = []

    async def slow(request):
        await asyncio.Event().wait()

    monkeypatch.setattr(agent, "TIMEOUT_S", 0.6)
    status, leads = simulate(
        monkeypatch, AsyncMock(return_value=x_hits()), slow, events
    )
    assert status == "partial" and len(leads) == 3
    assert sorted(
        [d for k, d in events if k == "lead"], key=lambda d: d["source_url"]
    ) == [lead.model_dump(mode="json") for lead in leads]


@pytest.mark.parametrize(
    "request_text",
    [
        "Has anyone found a solution?",
        "I still haven't solved this.",
        "I need this resolved.",
        "I got promoted to manager.",
        "My free trial ended, what else works?",
    ],
)
def test_unresolved_requests_stay_open(request_text):
    post = Post(
        url=URL, author="pat", text=f"{request_text} {QUOTE}", published_at=None
    )
    assert verify(post, VERDICT)


@pytest.mark.parametrize(
    ("url", "content"),
    [
        (URL, reddit(QUOTE) + "\nComments are locked"),
        (URL, reddit(QUOTE) + "\nArchived post"),
        (
            "https://www.agingcare.com/questions/q.htm",
            "\npat Asked yesterday\n[# Help](https://www.agingcare.com/questions/q.htm)\nFollow\nUnfollow\nShare\n"
            + QUOTE
            + "\n\nPost Answer\nClosed for comment",
        ),
        (
            "https://github.com/org/repo/issues/1",
            "Title\nClosed\n## Description\n[@pat](https://github.com/pat)\nIssue body actions\n"
            + QUOTE
            + "\n## Activity",
        ),
        (
            "https://github.com/org/repo/discussions/1",
            "- Status: Answered\n- Author: pat\n---\n" + QUOTE,
        ),
    ],
)
def test_closed_pages_are_not_qualified(url, content):
    assert isolate(Page(url=url, full_content=content)) is None


@pytest.mark.parametrize(
    "draft", ["Check www.example.com?", "Try example.com?", "Hello there"]
)
def test_link_or_missing_question_is_not_an_opener(draft):
    post = Post(url=URL, author="pat", text=QUOTE, published_at=None)
    assert verify(post, VERDICT.model_copy(update={"suggested_message": draft})) is None


def test_dropped_model_response_does_not_cancel_other_results(monkeypatch):
    events = []
    status, leads = simulate(
        monkeypatch,
        AsyncMock(return_value=x_hits()),
        web_result,
        events,
        failed_worker="researcher_web_1",
    )
    assert status == "partial" and len(leads) == 9
    assert "private error details" not in str(events)


def save_x_lead(monkeypatch, identify):
    monkeypatch.setattr(agent, "embed", AsyncMock(return_value=[1.0, 0.0]))
    monkeypatch.setattr(people, "identify", identify)
    events = []

    async def save():
        run = Research(None, lambda k, d: events.append((k, d)), DEFAULT_MODEL, "")
        run.plan = SimpleNamespace(profile=SimpleNamespace(segments=[]))
        run.problem = asyncio.create_task(agent.embed("problem"))
        worker = agent.Researcher(run, "researcher_x")
        hit = x_hits()[0]
        worker.posts[1] = Post(
            url=hit.url,
            author=hit.author,
            text=hit.text,
            published_at=hit.published_at,
            x_user=hit.user,
        )
        try:
            async with asyncio.timeout(0.05):
                await worker.save_lead(1, VERDICT)
        except TimeoutError:
            for key in list(run.pending):
                run.publish(key, run.semantic.get(key))

    asyncio.run(save())
    return next(data for kind, data in events if kind == "lead")


def test_lead_carries_the_author_contact(monkeypatch):
    for key in ("EXA_API_KEY", "HUNTER_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    contact = save_x_lead(monkeypatch, people.identify)["contact"]
    assert contact["display_name"] == "Pat Lee"
    assert contact["website"] == "https://acme.com"
    assert contact["email"] is None


def test_deadline_during_contact_lookup_keeps_the_lead_and_score(monkeypatch):
    async def hang(*_):
        await asyncio.sleep(5)

    lead = save_x_lead(monkeypatch, hang)
    assert lead["score_breakdown"]["mode"] == "full"
    assert lead["score_breakdown"]["semantic"] == 100
    contact = lead["contact"]
    assert (contact["handle"], contact["profile_url"]) == ("pat", "https://x.com/pat")
    assert contact["display_name"] is None


def test_missing_plan_is_a_fatal_error_for_api(monkeypatch):
    planner = SimpleNamespace(ainvoke=AsyncMock(return_value={}))
    monkeypatch.setattr(agent, "build_agent", lambda *_: planner)
    monkeypatch.setenv("PARALLEL_API_KEY", "test")
    with pytest.raises(ValueError, match="no search plan"):
        asyncio.run(agent.run("startup", lambda *_: None))
    assert planner.ainvoke.await_count == 2


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        (None, [1.0], None),
        ([], [1.0], None),
        ([1.0], [0.0], None),
        ([float("nan")], [1.0], None),
        ([1.0], [float("inf")], None),
        ([1.0], [1.0, 0.0], None),
        ([1.0], [-1.0], 0.0),
        ([1.0, 0.0], [0.0, 1.0], 0.0),
        ([1.0, 0.0], [3.0, 4.0], 60.0),
    ],
)
def test_similarity_distinguishes_missing_and_real_zero(left, right, expected):
    assert similarity(left, right) == expected


@pytest.mark.parametrize(
    ("segment", "fit", "expected"),
    [
        ("owner", True, "owner"),
        ("unknown", True, None),
        ("owner", False, None),
        (None, True, None),
    ],
)
def test_fit_is_earned_by_evidence_not_query(segment, fit, expected):
    post = Post(url=URL, author="pat", text=QUOTE, published_at=None)
    evidence = [MATCH, Evidence(signal="asks_for_solution", quote=QUOTE)]
    if fit:
        evidence.append(Evidence(signal="segment_fit", quote=QUOTE))
    verdict = VERDICT.model_copy(update={"segment_id": segment, "evidence": evidence})
    verified = verify(post, verdict, {"owner", "worker"})
    assert verified and verified.segment_id == expected
    lead = rank(post, verified, 50)
    assert lead.score_breakdown.context == (20 if expected else 0)
    assert ("segment_fit" in {item.signal for item in lead.evidence}) == bool(expected)


def test_query_coverage_after_limits():
    payload = plan().model_dump()
    payload["x_queries"] = [
        {"segment_id": "owner", "search": "scheduled shifts"}
    ] * 2 + [{"segment_id": "worker", "search": "missed shifts"}]
    with pytest.raises(ValueError, match="within budget"):
        Plan.model_validate(payload)
    payload = plan().model_dump()
    payload["web"][0]["queries"][0]["segment_id"] = "unknown"
    with pytest.raises(ValueError):
        Plan.model_validate(payload)
    for n in [1, 2, 3, 4, 5]:
        profile = plan().profile.model_dump()
        profile["segments"] = [
            {**profile["segments"][0], "id": f"s{i}"} for i in range(n)
        ]
        if n in (1, 5):
            with pytest.raises(ValueError):
                agent.Profile.model_validate(profile)
        else:
            assert len(agent.Profile.model_validate(profile).segments) == n


def test_invalid_quote_never_reaches_embedding_or_rank(monkeypatch):
    invalid = VERDICT.model_copy(
        update={
            "evidence": [
                MATCH,
                Evidence(signal="urgency", quote="deadline invented by the model"),
            ]
        }
    )
    monkeypatch.setattr(agent, "embed", AsyncMock(side_effect=AssertionError))
    monkeypatch.setattr(
        agent, "rank", lambda *_: pytest.fail("ranked invalid evidence")
    )

    async def go():
        async with httpx.AsyncClient() as http:
            r = Research(http, lambda *_: None, DEFAULT_MODEL, "")
            r.problem = asyncio.create_task(asyncio.sleep(0, result=[1.0]))
            r.plan = plan()
            worker = agent.Researcher(r, agent.SLOTS[1])
            worker.posts[1] = Post(url=URL, author="pat", text=QUOTE, published_at=None)
            assert (await worker.save_lead(1, invalid)).startswith("Rejected")
            await r.problem
            assert not r.leads

    asyncio.run(go())


def test_embedding_fallback_independent_of_run_status(monkeypatch):
    embedding = AsyncMock(return_value=None)
    status, leads = simulate(
        monkeypatch, AsyncMock(return_value=[]), web_result, [], embedding=embedding
    )
    assert status == "done" and len(leads) == 9
    assert all(l.score_breakdown.mode == "partial" for l in leads)
    embedding.assert_awaited_once_with("Shifts get missed")


def test_public_plan_and_opener_do_not_copy_private_details(monkeypatch):
    idea = "Scheduling restaurant shifts. 600 paying customers, $10k MRR. joe@example.com https://example.com/secret +1-415-555-1234"
    safe = agent.PRIVATE.sub("", idea)
    assert all(
        term not in safe
        for term in ("600", "10k", "MRR", "joe", "example", "secret", "415")
    )

    async def go():
        async with httpx.AsyncClient() as http:
            r = Research(http, lambda *_: None, DEFAULT_MODEL, safe)
            for private in (
                "joe@example.com",
                "$10k MRR",
                "https://test.io",
                "600 paying customers",
            ):
                proposed = plan()
                proposed.web[0].queries[0].search = private
                await r.save_plan(proposed)
                assert r.plan is None

    asyncio.run(go())

    post = Post(url=URL, author="pat", text=QUOTE, published_at=None)
    for idea, offer in [
        ("I’m exploring shift apps", False),
        ("I have no demo", False),
        ("I have a demo for restaurants", True),
    ]:
        checked = verify(post, VERDICT, introduction=agent.introduction(idea))
        assert checked and ("demo" in checked.suggested_message) == offer
    invented = VERDICT.model_copy(
        update={"suggested_message": "Can I show you a demo?"}
    )
    assert verify(post, invented) is None


def test_permalinks_keep_required_ids():
    assert agent.permalink(URL + "/title/reply?sort=new") == URL + "/title/"
    assert (
        agent.permalink("https://news.ycombinator.com/item?x=y&id=33#comment")
        == "https://news.ycombinator.com/item?id=33"
    )
    assert (
        agent.permalink("https://x.com/pat/status/234?ref=other")
        == "https://x.com/pat/status/234"
    )


def test_redact_founder_context_but_preserve_workflows():
    public = "A tool that finds revenue leakage for cafes and tracks overdue invoices."
    assert agent.PRIVATE.sub("", public) == public
    for private in [
        "200 freelance users",
        "40 restaurant customers",
        "Our company is AcmePayroll",
        "My name is Rob Example",
        "$3,000 monthly revenue",
    ]:
        assert agent.PRIVATE.search(private)

    async def go():
        async with httpx.AsyncClient() as http:
            r = Research(http, lambda *_: None, DEFAULT_MODEL, public)
            for target in ("profile", "source", "skipped"):
                proposed = plan()
                if target == "profile":
                    proposed.profile.segments[0].buyer = "owner@example.org"
                elif target == "source":
                    proposed.web[0].reason = "Founder has 200 freelance users"
                else:
                    proposed.skipped[0].reason = "Contact me at +1 415 555 5555"
                await r.save_plan(proposed)
                assert r.plan is None

    asyncio.run(go())


def test_bad_url_does_not_drop_other_results_or_escape_run(monkeypatch):
    events = []

    def mixed(request):
        response = web_result(request).json()
        response["results"].insert(0, {"url": "https://[invalid"})
        return httpx.Response(200, json=response)

    status, leads = simulate(monkeypatch, AsyncMock(return_value=[]), mixed, events)
    assert status == "done"
    assert len(leads) == 9
    assert all("[invalid" not in json.dumps(event) for event in events)


def test_timeout_during_embedding_releases_verified_posts(monkeypatch):
    async def slow(text):
        if text == "Shifts get missed":
            return [1.0]
        await asyncio.Event().wait()

    monkeypatch.setattr(agent, "TIMEOUT_S", 0.6)
    events = []
    status, leads = simulate(
        monkeypatch,
        AsyncMock(return_value=x_hits()),
        lambda _: httpx.Response(200, json={"results": []}),
        events,
        embedding=slow,
    )
    assert status == "partial" and len(leads) == 3
    assert all(l.score_breakdown.mode == "partial" for l in leads)
    assert sum(k == "lead" for k, _ in events) == 3


def test_equal_scores_sort_by_exact_emitted_url(monkeypatch):
    hits = x_hits()[:3]
    hits[0].url = "https://x.com/apple/status/1"
    hits[2].url = "https://x.com/Zebra/status/2"
    hits[0].author = "apple"
    hits[2].author = "Zebra"
    events = []
    _, leads = simulate(
        monkeypatch,
        AsyncMock(return_value=hits),
        lambda _: httpx.Response(200, json={"results": []}),
        events,
    )
    assert [lead.source_url for lead in leads] == [hits[2].url, hits[0].url]
    assert {d["source_url"] for k, d in events if k == "lead"} == {
        hits[0].url,
        hits[2].url,
    }


@pytest.mark.parametrize("slots", [(agent.SLOTS[0],), (*agent.SLOTS, agent.SLOTS[0])])
def test_planner_cannot_duplicate_assignments_or_delegate_sequentially(
    monkeypatch, slots
):
    events = []
    status, leads = simulate(
        monkeypatch,
        AsyncMock(return_value=x_hits()),
        web_result,
        events,
        assignments=slots,
    )
    assert status == "partial" and not leads
    assert not any("search" in d for _, d in events)


def test_embedding_provider_sends_only_input_and_never_parallel_credentials(
    monkeypatch,
):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fixture-key")
    monkeypatch.setenv("PARALLEL_API_KEY", "other-provider")
    responses = iter(
        [
            {"model": "text-embedding-3-small", "data": [{"embedding": [0.0, 1.0]}]},
            {"model": "other-model", "data": [{"embedding": [1.0, 0.0]}]},
            {"model": "text-embedding-3-small", "data": []},
            {"model": "text-embedding-3-small", "data": [{"embedding": ["secret"]}]},
        ]
    )

    async def handler(request):
        assert request.url.host == "openrouter.ai"
        assert request.headers["authorization"] == "Bearer fixture-key"
        assert "x-api-key" not in request.headers
        assert json.loads(request.content) == {
            "input": QUOTE,
            "model": agent.EMBEDDING_MODEL,
            "encoding_format": "float",
        }
        return httpx.Response(200, json=next(responses))

    factory = httpx.AsyncClient
    monkeypatch.setattr(
        agent.httpx,
        "AsyncClient",
        lambda: factory(transport=httpx.MockTransport(handler)),
    )
    assert asyncio.run(agent.embed(QUOTE)) == [0.0, 1.0]
    for _ in range(3):
        assert asyncio.run(agent.embed(QUOTE)) is None


@pytest.mark.parametrize(("semantic", "mode"), [(None, "partial"), (1.0, "full")])
def test_planner_failure_after_verified_result_is_partial(monkeypatch, semantic, mode):
    async def fail_after_evidence(research):
        research.plan = plan()
        post = Post(url=URL, author="pat", text=QUOTE, published_at=None)
        research.pending[canonical(URL)] = post, VERDICT
        research.semantic[canonical(URL)] = semantic
        raise agent.NoResponseError("private")

    def planner(research, _model):
        async def invoke(_inputs):
            await fail_after_evidence(research)

        return SimpleNamespace(ainvoke=invoke)

    monkeypatch.setenv("PARALLEL_API_KEY", "test")
    monkeypatch.setattr(agent, "build_agent", planner)
    events = []
    status, leads = asyncio.run(
        agent.run("startup", lambda k, d: events.append((k, d)))
    )
    assert status == "partial" and len(leads) == 1
    assert leads[0].score_breakdown.mode == mode
    assert "private" not in str(events)


def test_repeated_calls_cannot_escape_source_or_reset_budget(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return web_result(request)

    async def go():
        async with httpx.AsyncClient(
            base_url="https://api.test", transport=httpx.MockTransport(handler)
        ) as http:
            r = Research(http, lambda *_: None, DEFAULT_MODEL, "idea", plan=plan())
            first = agent.Researcher(r, "researcher_web_1")
            other = agent.Researcher(r, "researcher_web_2")
            assert "No unused" in await first.search_web()
            r.delegated.update([first.name, other.name])
            await first.search_web()
            assert "No unused" in await first.search_web()
            assert (await first.save_lead(1, VERDICT)).startswith("Rejected")
            assert json.loads(await first.extract_pages([4, 4, 99, 3]))[0]["id"] == 4
            await first.extract_pages([1, 2, 5])
            assert set(first.posts) == {4, 3, 1}
            assert first.posts[1].published_at == date(2026, 9, 4)
            assert "No eligible" in await first.extract_pages([5])
            assert (await other.save_lead(1, VERDICT)).startswith("Rejected")
            assert await first.save_lead(1, VERDICT) == "Saved."
            assert "Duplicate" in await first.save_lead(1, VERDICT)
            assert len(r.leads) == 1 and len(r.requested) == 3

    asyncio.run(go())

    assert Counter(calls) == {"/v1/search": 2, "/v1/extract": 2}


def test_typography_quotes_match_while_preserving_case_sensitivity():
    post = Post(
        url=URL,
        author="pat",
        text="My \u201cQA\u201d is poking at it \u2014 it\u2019s rough",
        published_at=None,
    )
    smart_match = Evidence(
        signal="problem_matches", quote='My "QA" is poking at it \u2014 it\'s rough'
    )
    verdict = VERDICT.model_copy(update={"evidence": [smart_match]})
    assert verify(post, verdict) is not None
    wrong_case = Evidence(
        signal="problem_matches", quote='my "qa" is poking at it \u2014 it\'s rough'
    )
    assert verify(post, VERDICT.model_copy(update={"evidence": [wrong_case]})) is None


def test_compose_message_places_intro_before_final_question():
    post = Post(url=URL, author="pat", text=QUOTE, published_at=None)
    two_sentence = VERDICT.model_copy(
        update={
            "suggested_message": "Losing three hours a week to shift swaps adds up fast. What breaks first when someone calls out last minute?"
        }
    )
    checked = verify(
        post, two_sentence, introduction=agent.introduction("I have a demo for this")
    )
    assert checked is not None
    assert checked.suggested_message == (
        "Losing three hours a week to shift swaps adds up fast. "
        "I have a demo for this if it's useful. "
        "What breaks first when someone calls out last minute?"
    )
    assert checked.suggested_message.endswith("?")

    one_sentence = verify(
        post, VERDICT, introduction=agent.introduction("Exploring scheduling ideas")
    )
    assert one_sentence is not None
    assert one_sentence.suggested_message.startswith("I'm exploring a tool")
    assert one_sentence.suggested_message.endswith("?")

    abbrev = VERDICT.model_copy(
        update={"suggested_message": "Did you weigh Pulumi vs. Terraform?"}
    )
    checked_abbrev = verify(
        post, abbrev, introduction=agent.introduction("Exploring infra")
    )
    assert checked_abbrev is not None
    assert (
        checked_abbrev.suggested_message
        == "I'm exploring a tool for this. Did you weigh Pulumi vs. Terraform?"
    )

    eg = VERDICT.model_copy(
        update={"suggested_message": "Which fails first, e.g. Tool calls or routing?"}
    )
    checked_eg = verify(post, eg, introduction=agent.introduction("Exploring agents"))
    assert checked_eg is not None
    assert checked_eg.suggested_message.startswith(
        "I'm exploring a tool for this. Which"
    )

    lower_q = VERDICT.model_copy(
        update={"suggested_message": "Manual QA breaks fast. npm installs fail too?"}
    )
    checked_lower = verify(
        post, lower_q, introduction=agent.introduction("Exploring agents")
    )
    assert checked_lower is not None
    assert (
        checked_lower.suggested_message
        == "Manual QA breaks fast. I'm exploring a tool for this. npm installs fail too?"
    )


def test_low_priority_filters_promo_and_recent_candidates_sort_first(monkeypatch):
    recent_date = date.today() - timedelta(days=5)
    old_date = date.today() - timedelta(days=200)

    def handler(request):
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "url": "https://www.reddit.com/r/A/comments/old1/old",
                        "title": "Old question",
                        "publish_date": str(old_date),
                        "excerpts": ["How do you test agents?"],
                    },
                    {
                        "url": "https://www.reddit.com/r/A/comments/promo1/promo",
                        "title": "Roast my new agent testing app",
                        "publish_date": str(recent_date),
                        "excerpts": ["Just launched our beta"],
                    },
                    {
                        "url": "https://www.reddit.com/r/A/comments/fresh1/fresh",
                        "title": "Agent keeps breaking in prod",
                        "publish_date": str(recent_date),
                        "excerpts": ["Prompt changes keep breaking tool calls"],
                    },
                ]
            },
        )

    async def go():
        async with httpx.AsyncClient(
            base_url="https://api.test", transport=httpx.MockTransport(handler)
        ) as http:
            r = Research(http, lambda *_: None, DEFAULT_MODEL, "idea", plan=plan())
            batch = await r._fetch_web(plan().web[0])
            urls = [p.url for p in batch.pages]
            assert urls[0].endswith("/fresh")
            assert urls[-1].endswith("/promo")

    asyncio.run(go())


def test_agingcare_without_www_isolates_cleanly():
    body = (
        "\npat Posted yesterday\n"
        "[# Need help](https://agingcare.com/discussions/need-help-1.htm)\n"
        "Follow\nUnfollow\nShare\n" + QUOTE + "\n\nPost Comment\nReply text"
    )
    post = isolate(
        Page(
            url="https://www.agingcare.com/discussions/need-help-1.htm",
            full_content=body,
        )
    )
    assert (
        post
        and post.author == "pat"
        and QUOTE in post.text
        and "Reply text" not in post.text
    )


def test_low_priority_keeps_buyers_and_clean_preview_preserves_body():
    buyer1 = Page(
        url=URL,
        title="We're building an internal support agent and every prompt change breaks it",
        excerpts=["We are building agents at work and regressions slip into prod"],
    )
    buyer2 = Page(
        url=URL,
        title="I followed the tutorial but my agent still fails",
        excerpts=["Still stuck after following the tutorial"],
    )
    promo = Page(
        url=URL,
        title="We\u2019re launching our new agent platform",
        excerpts=["Sign up today"],
    )
    assert not buyer1.low_priority()
    assert not buyer2.low_priority()
    assert promo.low_priority()

    preview = agent._clean_preview(
        [
            "[Skip to main content](#main) [Go to AI_Agents](https://reddit.com/r/AI_Agents/) When we Go to production things break"
        ]
    )
    assert preview == "When we Go to production things break"


def test_mixed_batch_retries_rejected_lead_once_then_stops(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "fixture")
    monkeypatch.setenv("PARALLEL_API_KEY", "fixture")
    monkeypatch.setitem(
        sys.modules, "x_search", SimpleNamespace(search_x=AsyncMock(return_value=[]))
    )
    monkeypatch.setattr(agent, "embed", AsyncMock(return_value=[1.0, 0.0]))
    ids = count()
    researcher_turns = Counter()

    async def respond(self, messages, **kwargs):
        tools = {t["function"]["name"] for t in kwargs["tools"]}
        last = messages[-1]
        calls = []

        def call(tool_name, **args):
            calls.append(
                {
                    "name": tool_name,
                    "args": args,
                    "id": str(next(ids)),
                    "type": "tool_call",
                }
            )

        if "task" in tools:
            if not isinstance(last, ToolMessage):
                call("save_plan", plan=plan().model_dump())
            elif last.name == "save_plan":
                for name in agent.SLOTS:
                    call("task", subagent_type=name, description=f"Research {name}")
        else:
            worker_msg = messages[1].content
            if not isinstance(last, ToolMessage):
                call("search_web")
            elif last.name == "search_web":
                candidates = json.loads(last.text)["candidates"]
                if candidates:
                    call("extract_pages", ids=[p["id"] for p in candidates[:2]])
            elif last.name == "extract_pages":
                posts = json.loads(last.text)
                if "researcher_web_1" in worker_msg:
                    # One valid lead + one bad-quote lead in the same batch.
                    call(
                        "save_lead",
                        candidate_id=posts[0]["id"],
                        verdict=VERDICT.model_dump(),
                    )
                    bad = VERDICT.model_copy(
                        update={
                            "evidence": [
                                Evidence(
                                    signal="problem_matches", quote="wrong quote here"
                                )
                            ]
                        }
                    )
                    call(
                        "save_lead",
                        candidate_id=posts[1]["id"],
                        verdict=bad.model_dump(),
                    )
                elif "researcher_web_2" in worker_msg:
                    # Fails twice: should stop after 1 retry.
                    bad = VERDICT.model_copy(
                        update={
                            "evidence": [
                                Evidence(
                                    signal="problem_matches", quote="wrong quote here"
                                )
                            ]
                        }
                    )
                    call(
                        "save_lead",
                        candidate_id=posts[0]["id"],
                        verdict=bad.model_dump(),
                    )
                else:
                    for post in posts:
                        call(
                            "save_lead",
                            candidate_id=post["id"],
                            verdict=VERDICT.model_dump(),
                        )
            elif last.name == "save_lead":
                researcher_turns[worker_msg] += 1
                if "researcher_web_1" in worker_msg:
                    # Retry the failed candidate with a valid quote.
                    call("save_lead", candidate_id=2, verdict=VERDICT.model_dump())
                elif "researcher_web_2" in worker_msg:
                    # Fail again; researcher must finish after this retry.
                    bad = VERDICT.model_copy(
                        update={
                            "evidence": [
                                Evidence(
                                    signal="problem_matches", quote="still wrong quote"
                                )
                            ]
                        }
                    )
                    call("save_lead", candidate_id=1, verdict=bad.model_dump())
        message = AIMessage(content="" if calls else "Done", tool_calls=calls)
        return ChatResult(generations=[ChatGeneration(message=message)])

    monkeypatch.setattr(agent.ChatOpenRouter, "_agenerate", respond)
    factory = httpx.AsyncClient
    monkeypatch.setattr(
        agent.httpx,
        "AsyncClient",
        lambda **kwargs: factory(**kwargs, transport=httpx.MockTransport(web_result)),
    )
    events = []
    status, leads = asyncio.run(
        agent.run("startup", lambda k, d: events.append((k, d)))
    )
    assert status == "done"
    # web_1 saved 2 (1 initial + 1 recovered on retry), web_2 saved 0 (stopped after 1 retry), web_3 saved 2.
    assert len(leads) == 4
    assert all(turns == 1 for turns in researcher_turns.values())
    assert sum(k == "progress" and "rejected" in d for k, d in events) == 1
