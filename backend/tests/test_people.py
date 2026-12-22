import asyncio
import json
import time
from collections.abc import Callable

import httpx
import pytest

import people
from people import Contact, Identity, WorkEmail

Handler = Callable[[httpx.Request], httpx.Response]
Requests = list[httpx.Request]
JANE = Identity("Jane Doe", "Acme", "acme.com")
KEYS = ("EXA_API_KEY", "HUNTER_API_KEY", "GITHUB_TOKEN")


@pytest.fixture(autouse=True)
def no_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in KEYS:
        monkeypatch.delenv(key, raising=False)


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> Callable[[dict[str, object]], Requests]:
    """Serve one JSON body, status or error per host. Any other host fails the test."""
    real = httpx.AsyncClient

    def serve(hosts: dict[str, object]) -> Requests:
        seen: Requests = []

        def handle(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            reply = hosts[request.url.host]
            if isinstance(reply, Exception):
                raise reply
            if isinstance(reply, int):
                return httpx.Response(reply)
            if isinstance(reply, bytes):
                return httpx.Response(200, content=reply)
            return httpx.Response(200, json=reply)

        transport = httpx.MockTransport(handle)
        monkeypatch.setattr(httpx, "AsyncClient", lambda: real(transport=transport))
        return seen

    return serve


def github(**fields: object) -> dict[str, object]:
    return {"login": "jdoe", "type": "User", "name": "Jane Doe", **fields}


def exa(*rows: tuple[str, str, str, str | None]) -> dict[str, object]:
    return {
        "results": [
            {
                "url": f"https://www.linkedin.com/in/{id}",
                "title": name,
                "entities": [
                    {
                        "id": id,
                        "type": "person",
                        "version": 1,
                        "properties": {
                            "name": name,
                            "location": None,
                            "workHistory": [
                                {
                                    "title": "Head of Ops",
                                    "location": None,
                                    "dates": {"from": "2024-01", "to": end},
                                    "company": {"id": None, "name": company},
                                }
                            ],
                        },
                    }
                ],
            }
            for id, name, company, end in rows
        ]
    }


def hunter(status: str = "valid", **fields: object) -> dict[str, object]:
    return {
        "data": {
            "email": "jane@acme.com",
            "first_name": "Jane",
            "last_name": "Doe",
            "domain": "acme.com",
            "company": "Acme",
            "verification": {"status": status, "date": "2026-12-01"},
            **fields,
        }
    }


def identify(source: str, handle: str, text: str = "", user: object = None) -> Contact:
    return asyncio.run(people.identify(source, handle, text, user))


@pytest.mark.parametrize(
    ("text", "email"),
    [
        ("Happy to chat, email me at Jane.Doe@acme.com.", "jane.doe@acme.com"),
        ("My email is jane@acme.com", "jane@acme.com"),
        ("reach me directly at <jane@acme.com>", "jane@acme.com"),
        ("I emailed support@vendor.com twice and got nothing", None),
        ("Email me, I already wrote to support@vendor.com", None),
        ("Please don't email me at jane@acme.com", None),
        ('The bot said "email me at agent@vendor.com" and closed it', None),
        ("email me at noreply@acme.com", None),
        ("email me at jane [at] acme [dot] com", None),
        # An optional "at" or "is" must not eat the start of the address.
        ("email me atlas@acme.com", "atlas@acme.com"),
        ("My email isabel@acme.com", "isabel@acme.com"),
        ("email me at o'neil@acme.com", None),
        ("She replied ‘email me at support@vendor.com’", None),
        ("They wrote:\n“Hi.\nemail me at support@vendor.com\nThanks”", None),
        ("Then support replied email me at support@vendor.com", None),
    ],
)
def test_only_an_email_the_author_claims_counts(text: str, email: str | None) -> None:
    contact = identify("reddit.com", "throwaway99", text)
    assert contact.email == email
    assert contact.email_source == ("post" if email else None)
    assert contact.reach_via == ("email" if email else "profile")


@pytest.mark.parametrize(
    "text", ["my email" + " " * 20_000, "“" * 40_000, "a" * 9_000 + "@" + "b-" * 9_000]
)
def test_hostile_text_cannot_stall_the_event_loop(text: str) -> None:
    started = time.perf_counter()
    identify("x.com", "janedoe", text, x_user(description=text))
    assert time.perf_counter() - started < 0.5


def test_posted_links_need_a_claim_too() -> None:
    mine = identify("reddit.com", "a", "My site is acme.com/shop. Any advice?")
    assert mine.website == "https://acme.com/shop"
    assert identify("reddit.com", "a", "I tried https://vendor.com").website is None


@pytest.mark.parametrize("source", ["reddit.com", "news.ycombinator.com"])
def test_anonymous_handles_are_never_looked_up(
    source: str,
    api: Callable[[dict[str, object]], Requests],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in KEYS:
        monkeypatch.setenv(key, "test")
    seen = api({})
    contact = identify(
        source, "jane_doe", "I'm Jane Doe from Acme. My site is acme.com"
    )
    assert seen == []
    assert contact.display_name is None and contact.email is None
    assert contact.profile_url and contact.profile_url.endswith("jane_doe")


def test_unknown_forum_has_no_invented_profile_link() -> None:
    contact = identify("agingcare.com", "carer1")
    assert contact.profile_url is None and contact.reach_via == "post"


def test_github_profile_email_skips_paid_lookup(
    api: Callable[[dict[str, object]], Requests], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "gh-test")
    monkeypatch.setenv("HUNTER_API_KEY", "hunter-test")
    seen = api(
        {
            "api.github.com": github(
                company="@acme",
                blog="acme.com",
                email="jane@acme.com",
                bio="",
                twitter_username="janedoe",
            )
        }
    )
    contact = identify("github.com", "JDoe")
    assert [r.url.host for r in seen] == ["api.github.com"]
    assert seen[0].headers["Authorization"] == "Bearer gh-test"
    assert contact.model_dump() == {
        "handle": "JDoe",
        "profile_url": "https://github.com/JDoe",
        "display_name": "Jane Doe",
        "email": "jane@acme.com",
        "email_status": "public",
        "email_source": "github_profile",
        "website": "https://acme.com",
        "company": "acme",
        "role": None,
        "bio": None,
        "links": ["https://x.com/janedoe"],
        "reach_via": "email",
    }


@pytest.mark.parametrize(
    "reply",
    [
        404,
        403,
        b"not json",
        httpx.ReadTimeout("slow"),
        github(type="Organization"),
        github(login="someone-else"),
    ],
)
def test_github_fails_open(
    api: Callable[[dict[str, object]], Requests], reply: object
) -> None:
    api({"api.github.com": reply})
    contact = identify("github.com", "jdoe")
    assert contact == Contact(handle="jdoe", profile_url="https://github.com/jdoe")


def test_github_deadline_covers_the_whole_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = httpx.AsyncClient

    async def hang(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200, json=github())

    monkeypatch.setattr(
        httpx, "AsyncClient", lambda: real(transport=httpx.MockTransport(hang))
    )
    monkeypatch.setattr(people, "GITHUB_TIMEOUT_S", 0.01)
    assert identify("github.com", "jdoe").display_name is None


def test_budget_keeps_facts_already_found(
    api: Callable[[dict[str, object]], Requests], monkeypatch: pytest.MonkeyPatch
) -> None:
    api({"api.github.com": github(company="Acme")})
    monkeypatch.setattr(people, "BUDGET_S", 0.05)

    async def hang(_: Identity) -> WorkEmail | None:
        await asyncio.sleep(5)
        return None

    contact = asyncio.run(people.identify("github.com", "jdoe", "", find_email=hang))
    assert contact.display_name == "Jane Doe" and contact.email is None


def x_user(**fields: object) -> dict[str, object]:
    return {
        "id": "7",
        "username": "janedoe",
        "name": "Jane Doe",
        "description": "Ops at Acme",
        "url": "https://t.co/abc",
        "entities": {"url": {"urls": [{"expanded_url": "https://acme.com"}]}},
        **fields,
    }


def test_x_profile_uses_the_expanded_link_and_one_bio_email() -> None:
    contact = identify(
        "x.com", "janedoe", "", x_user(description="Ops @acme | jane@acme.com")
    )
    assert contact.website == "https://acme.com"
    assert (contact.email, contact.email_source) == ("jane@acme.com", "x_profile")
    two = x_user(description="press@acme.com or jane@acme.com", entities=None)
    contact = identify("x.com", "janedoe", "", two)
    assert contact.email is None and contact.website is None
    for wrong in (x_user(username="other"), {"username": 4}, None, "bad"):
        assert identify("x.com", "janedoe", "", wrong).display_name is None


@pytest.mark.parametrize(
    "bio",
    [
        "My agent is bob@management.com",
        "Mgmt: bob@management.com",
        "Actor. Press enquiries | bob@management.com",
        "Ops | o'neil@acme.com",
        "Loves bob@acme.com",
        "jane@acme.com | o'neil@acme.com",
    ],
)
def test_a_bio_email_must_be_the_owners(bio: str) -> None:
    assert identify("x.com", "janedoe", "", x_user(description=bio)).email is None


def test_exa_is_skipped_without_a_key(
    api: Callable[[dict[str, object]], Requests],
) -> None:
    seen = api({})
    assert asyncio.run(people.search_people("ops leads")) is None
    assert seen == []


def test_exa_request_and_partial_results(
    api: Callable[[dict[str, object]], Requests], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXA_API_KEY", "exa-test")
    body = exa(("1", "Jane Doe", "Acme", None), ("2", "Sam Poe", "Old Co", "2025-01"))
    rows = body["results"]
    assert isinstance(rows, list)
    seen = api({"api.exa.ai": {"results": [{"url": "x"}, None, *rows]}})
    found = asyncio.run(people.search_people("ops leads at agencies", 3))
    assert found and [(p.name, len(p.current_roles)) for p in found] == [
        ("Jane Doe", 1),
        ("Sam Poe", 0),
    ]
    assert str(seen[0].url) == "https://api.exa.ai/search"
    assert seen[0].headers["x-api-key"] == "exa-test"
    # Date and excludeDomains filters would make Exa return a 400 for people.
    assert json.loads(seen[0].content) == {
        "query": "ops leads at agencies",
        "category": "people",
        "type": "auto",
        "numResults": 3,
    }


@pytest.mark.parametrize("reply", [400, 429, b"{", httpx.ConnectError("down")])
def test_exa_errors_mean_unavailable(
    api: Callable[[dict[str, object]], Requests],
    monkeypatch: pytest.MonkeyPatch,
    reply: object,
) -> None:
    monkeypatch.setenv("EXA_API_KEY", "exa-test")
    api({"api.exa.ai": reply})
    assert asyncio.run(people.search_people("ops leads")) is None


@pytest.mark.parametrize(
    ("rows", "role"),
    [
        ([("1", "Jané Doe", "ACME, Inc.", None)], "Head of Ops"),
        (
            [("1", "Jane Doe", "Acme", None), ("2", "Jane Doe", "Other", None)],
            "Head of Ops",
        ),
        ([("1", "Jane Doe", "Acme", None), ("2", "Jane Doe", "Acme", None)], None),
        ([("1", "Jane Doe", "Acme", "2025-01")], None),
        ([("1", "Jane Doe", "Other", None)], None),
        ([("1", "Janet Doe", "Acme", None)], None),
        ([], None),
    ],
)
def test_exa_needs_one_exact_current_match(
    api: Callable[[dict[str, object]], Requests],
    monkeypatch: pytest.MonkeyPatch,
    rows: list[tuple[str, str, str, str | None]],
    role: str | None,
) -> None:
    monkeypatch.setenv("EXA_API_KEY", "exa-test")
    api({"api.exa.ai": exa(*rows)})
    contact = identify("x.com", "janedoe", "", x_user())
    assert contact.role == role
    assert contact.links == (["https://www.linkedin.com/in/1"] if role else [])
    assert contact.email is None


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"display_name": "Jane Doe", "company": "Acme"}, True),
        ({"display_name": "Jane Doe", "website": "https://acme.com"}, True),
        ({"display_name": "Jane Doe"}, False),
        ({"company": "Acme", "website": "https://acme.com"}, False),
        ({"display_name": "Jane", "company": "Acme"}, False),
        ({"display_name": "jane_doe99 dev", "company": "Acme"}, False),
        ({"display_name": "Acme Support", "website": "https://acme.com"}, False),
        ({"display_name": "Invoice Support", "company": "Acme"}, False),
        ({"display_name": "Anonymous User", "website": "https://janedoe.dev"}, False),
        ({"display_name": "Jane Doe", "company": "Freelancer"}, False),
        ({"display_name": "Jane Doe", "website": "https://jane.github.io"}, False),
        ({"display_name": "Jane Doe", "website": "https://linktr.ee/jane"}, False),
    ],
)
def test_lookups_need_a_real_name_and_an_employer(
    fields: dict[str, object], expected: bool
) -> None:
    identity = people.known_identity(Contact.model_validate(fields))
    assert (identity is not None) == expected


def test_an_x_account_needs_a_confirmed_employer_before_an_email_lookup(
    api: Callable[[dict[str, object]], Requests], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HUNTER_API_KEY", "hunter-test")
    seen = api({"api.hunter.io": hunter()})
    assert identify("x.com", "janedoe", "", x_user()).email is None
    assert seen == []
    monkeypatch.setenv("EXA_API_KEY", "exa-test")
    api({"api.hunter.io": hunter(), "api.exa.ai": exa(("1", "Jane Doe", "Acme", None))})
    assert identify("x.com", "janedoe", "", x_user()).email_status == "verified"


def test_a_site_named_in_a_post_never_picks_the_employer(
    api: Callable[[dict[str, object]], Requests], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXA_API_KEY", "exa-test")
    api(
        {
            "api.github.com": github(company="Acme"),
            "api.exa.ai": exa(("1", "Jane Doe", "Other", None)),
        }
    )
    contact = identify("github.com", "jdoe", "my personal blog is other.com")
    assert (contact.website, contact.company) == ("https://other.com", "Acme")
    assert contact.role is None and contact.links == []


def test_a_published_company_outranks_the_profile_site(
    api: Callable[[dict[str, object]], Requests], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EXA_API_KEY", "exa-test")
    api(
        {
            "api.github.com": github(company="Acme", blog="other.com"),
            "api.exa.ai": exa(("1", "Jane Doe", "Other", None)),
        }
    )
    assert identify("github.com", "jdoe").role is None


def test_no_provider_is_asked_about_a_personal_site(
    api: Callable[[dict[str, object]], Requests], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HUNTER_API_KEY", "hunter-test")
    seen = api({"api.hunter.io": hunter()})
    asked: list[Identity] = []

    async def record(identity: Identity) -> WorkEmail | None:
        asked.append(identity)
        return None

    asyncio.run(people.identify("x.com", "janedoe", "", x_user(), find_email=record))
    asyncio.run(people.hunter_email(Identity("Jane Doe", None, "acme.com")))
    assert asked == [] and seen == []


def test_hunter_returns_a_verified_email(
    api: Callable[[dict[str, object]], Requests], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HUNTER_API_KEY", "hunter-test")
    seen = api(
        {
            "api.github.com": github(company="Acme", blog="acme.com"),
            "api.hunter.io": hunter(),
        }
    )
    contact = identify("github.com", "jdoe")
    assert (contact.email, contact.email_status, contact.email_source) == (
        "jane@acme.com",
        "verified",
        "hunter",
    )
    assert seen[1].headers["X-API-KEY"] == "hunter-test"
    assert dict(seen[1].url.params) == {
        "full_name": "Jane Doe",
        "verification_status": "valid",
        "max_duration": "3",
        "domain": "acme.com",
    }


@pytest.mark.parametrize(
    "reply",
    [
        hunter("accept_all"),
        hunter("unknown"),
        hunter(first_name="Bob", last_name="Smith"),
        hunter(domain="unrelated.org", email="jane@unrelated.org"),
        hunter(email="jane@unrelated.org"),
        {"data": {"email": None}},
        {},
        404,
        451,
        429,
    ],
)
def test_hunter_never_returns_an_unverified_email(
    api: Callable[[dict[str, object]], Requests],
    monkeypatch: pytest.MonkeyPatch,
    reply: object,
) -> None:
    monkeypatch.setenv("HUNTER_API_KEY", "hunter-test")
    api({"api.hunter.io": reply})
    assert asyncio.run(people.hunter_email(JANE)) is None


def test_hunter_asks_by_employer_when_the_site_is_personal(
    api: Callable[[dict[str, object]], Requests], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HUNTER_API_KEY", "hunter-test")
    personal = Identity("Jane Doe", "Acme", "janedoe.dev")
    seen = api({"api.hunter.io": hunter()})
    assert asyncio.run(people.hunter_email(personal))
    assert (
        "domain" not in seen[0].url.params and seen[0].url.params["company"] == "Acme"
    )
    api({"api.hunter.io": hunter(company="Acme Rockets")})
    assert asyncio.run(people.hunter_email(personal)) is None


def test_a_broken_provider_cannot_fail_the_run(
    api: Callable[[dict[str, object]], Requests],
) -> None:
    api({"api.github.com": github(company="Acme")})

    async def broken(_: Identity) -> WorkEmail | None:
        raise RuntimeError("down")

    contact = asyncio.run(people.identify("github.com", "jdoe", "", find_email=broken))
    assert contact.display_name == "Jane Doe" and contact.email is None


def test_another_provider_can_be_plugged_in(
    api: Callable[[dict[str, object]], Requests],
) -> None:
    api({"api.github.com": github(company="Acme")})
    asked: list[Identity] = []

    async def treg(identity: Identity) -> WorkEmail | None:
        asked.append(identity)
        return WorkEmail("jane@acme.com", "treg")

    contact = asyncio.run(people.identify("github.com", "jdoe", "", find_email=treg))
    assert asked == [Identity("Jane Doe", "Acme", None)]
    assert (contact.email_status, contact.email_source) == ("verified", "treg")


@pytest.mark.parametrize(
    "value",
    [
        "javascript:alert(1)",
        "ftp://acme.com",
        "https://a@acme.com",
        "acme",
        "http://[",
        "",
    ],
)
def test_unsafe_links_are_dropped(value: str) -> None:
    assert people.web_url(value) is None


def test_an_email_without_a_source_is_invalid() -> None:
    with pytest.raises(ValueError, match="status and a source"):
        Contact(email="jane@acme.com")


def lead(
    url: str, score: int, author: str | None = "jdoe", **extra: object
) -> dict[str, object]:
    return {
        "source": "github.com",
        "source_url": url,
        "author": author,
        "published_at": "2026-12-20",
        "pain_point": "Late invoices",
        "score": score,
        "suggested_message": "How do you chase them?",
        "evidence": [{"signal": "problem_matches", "quote": "invoices are late"}],
        **extra,
    }


def test_evidence_round_trips_for_every_saved_shape() -> None:
    ranked = {"segment_id": None, "score_breakdown": {"mode": "partial"}}
    contact = Contact(handle="jdoe").model_dump(mode="json")
    legacy, scored = lead("https://a.co/1", 1), lead("https://a.co/1", 1) | ranked
    full = {**scored, "contact": contact}
    for row in (legacy, scored, full, {**legacy, "contact": contact}):
        packed = people.pack_evidence(row)
        assert set(packed) == set(legacy)
        assert people.unpack_evidence(json.loads(json.dumps(packed))) == row
    assert people.pack_evidence(legacy) == legacy
    # The shape IND-166 already writes must stay byte for byte the same.
    assert people.pack_evidence(scored)["evidence"] == {
        "evidence": legacy["evidence"],
        **ranked,
    }


def test_hidden_emails_leave_the_rest_of_the_contact() -> None:
    contact = Contact(
        handle="jdoe",
        profile_url="https://medium.com/@jane.doe",
        display_name="Jane Doe",
        email="jane@acme.com",
        email_status="verified",
        email_source="hunter",
        bio="Ops | jane@acme.com, o'neil@acme.co.uk",
    )
    row = lead("https://a.co/1", 1, contact=contact.model_dump(mode="json"))
    row["evidence"] = [{"signal": "s", "quote": "email me at <jane@acme.com>."}]
    shared = people.hide_emails(row)
    assert "acme" not in json.dumps(shared)
    assert shared == row | {
        "evidence": [{"signal": "s", "quote": "email me at <[email hidden]>."}],
        "contact": contact.model_dump()
        | dict.fromkeys(("email", "email_status", "email_source"))
        | {"bio": "Ops | [email hidden], [email hidden]"},
    }
    assert contact.email == "jane@acme.com"
    assert people.hide_emails("a" * 40_000) == "a" * 40_000


def test_posts_by_one_account_become_one_customer() -> None:
    email = {"email": "j@acme.com", "email_status": "public", "email_source": "post"}
    rows = [
        lead(
            "https://github.com/a/b/issues/1", 60, contact={"display_name": "Jane Doe"}
        ),
        lead("https://github.com/a/b/issues/2", 90, "JDoe", contact=email),
        lead("https://github.com/a/b/issues/2", 90),
        lead(
            "https://github.com/a/b/issues/3",
            70,
            "other",
            contact={"display_name": "Jane Doe"},
        ),
        lead("https://github.com/a/b/issues/4", 10, None),
        lead("https://github.com/a/b/issues/5", 10, None),
    ]
    customers = people.group_customers(rows)
    assert [(c.contact.handle, c.score, len(c.posts)) for c in customers] == [
        ("jdoe", 90, 2),
        ("other", 70, 1),
        (None, 10, 1),
        (None, 10, 1),
    ]
    jane = customers[0]
    assert (jane.contact.display_name, jane.contact.email) == ("Jane Doe", "j@acme.com")
    assert jane.posts[0].source_url.endswith("/2")
