import asyncio
import logging
import os
import re
import unicodedata
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Literal, cast
from urllib.parse import quote, urlsplit

import httpx
from pydantic import (
    BaseModel,
    BeforeValidator,
    Field,
    StrictBool,
    ValidationError,
    computed_field,
    model_validator,
)

log = logging.getLogger("first10.people")
BUDGET_S = 8
GITHUB_TIMEOUT_S = 1.5
EXA_TIMEOUT_S = 4
HUNTER_TIMEOUT_S = 4

PROFILES = {
    "x.com": "https://x.com/{}",
    "github.com": "https://github.com/{}",
    "reddit.com": "https://www.reddit.com/user/{}",
    "news.ycombinator.com": "https://news.ycombinator.com/user?id={}",
}
# A link here says nothing about where its owner works.
SHARED_HOSTS = re.compile(
    r"(?:^|\.)(?:about\.me|beacons\.ai|behance\.net|bento\.me|bit\.ly|blogspot\.com|bsky\.app"
    r"|cal\.com|calendly\.com|carrd\.co|dev\.to|discord\.gg|dribbble\.com|facebook\.com"
    r"|git(?:hub|lab)\.(?:com|io)|google\.com|gumroad\.com|hashnode\.dev|instagram\.com|ko-fi\.com"
    r"|linkedin\.com|linktr\.ee|mastodon\.social|medium\.com|netlify\.app|notion\.(?:site|so)"
    r"|patreon\.com|producthunt\.com|reddit\.com|substack\.com|t\.co|t\.me|threads\.net|tiktok\.com"
    r"|tumblr\.com|twitch\.tv|twitter\.com|vercel\.app|wixsite\.com|wordpress\.com|x\.com"
    r"|ycombinator\.com|youtu\.be|youtube\.com)$"
)
NOT_EMPLOYERS = re.compile(
    r"freelancer?|self(?:employed)?|independent|consultant|student|none|na|unemployed|opentowork|home"
    r"|stealth(?:startup)?"
)
NOT_NAMES = re.compile(
    r"account|admin|anon(?:ymous)?|app|bot|community|deleted|disclosed|founder|guest|hidden|hq|human"
    r"|inc|incognito|labs|name|news|no|nobody|not|official|person|private|profile|real|redacted|someone"
    r"|studio|support|team|test|the|throwaway|unknown|user"
)

EMAIL = re.compile(r"[a-z0-9_][a-z0-9._%+-]*@(?:[a-z0-9-]+\.)+[a-z]{2,}")
WRAPPING = "<>()[]{}\"'“”‘’.,;:!?…"
# A bare address or link in a post is usually a vendor's, so the author must claim it. These
# capture the whole next word, which is then checked as a whole. Nothing is ever cut to fit.
POSTED_EMAIL = re.compile(
    r"(?<!n't )(?<!n’t )(?<!not )(?<!never )\b(?:(?:e-?mail|reach|contact|message|ping) me|my e-?mail(?: address)?)"
    r"(?: directly| anytime)?(?: at| on| via| is)?(?: ?: ?| - | )(\S+)",
    re.IGNORECASE,
)
POSTED_SITE = re.compile(
    r"\bmy (?:own |personal |company |business )?(?:web ?site|site|portfolio|blog)(?: is at| is| at|:) (\S+)",
    re.IGNORECASE,
)
QUOTE_MARK = re.compile(r"[\"“‘«„]|(?<!\w)'")
REPORTED = re.compile(
    r"\b(?:sa(?:y|ys|id|ying)|repl(?:y|ied|ies)|told|tells|wrote|writes|asked|answered|responded)\b",
    re.IGNORECASE,
)
# For hiding, so it is broader than EMAIL: quoted names, and @ as a URL or HTML escape.
# Slashes are excluded to keep links such as medium.com/@handle.
ADDRESS = re.compile(
    r"(?:\"[^\"\n]{1,64}\"|[^\s@<>()\[\]/:\"“”]{1,64})(?:@|＠|%(?:25)*40|&(?:#0*64|#x0*40|commat);)"
    r"[\w-]+(?:\.[\w-]+)+",
    re.IGNORECASE,
)

type Fields = dict[str, object]


def _clean(value: object) -> object:
    return " ".join(value.split())[:500] or None if isinstance(value, str) else value


Text = Annotated[str | None, BeforeValidator(_clean)]


class Contact(BaseModel):
    """Only facts the author published, or a provider verified, about this person."""

    handle: str | None = None
    profile_url: str | None = None
    display_name: Text = None
    email: str | None = None
    # public: the author published it. verified: a provider confirmed the mailbox.
    email_status: Literal["public", "verified"] | None = None
    email_source: (
        Literal["post", "x_profile", "github_profile", "hunter", "apollo", "treg"]
        | None
    ) = None
    website: str | None = None
    company: Text = None
    role: Text = None
    bio: Text = None
    links: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def traceable_email(self) -> "Contact":
        if (
            len({v is None for v in (self.email, self.email_status, self.email_source)})
            > 1
        ):
            raise ValueError("An email needs both a status and a source")
        return self

    @computed_field
    @property
    def reach_via(self) -> Literal["email", "profile", "website", "post"]:
        if self.email:
            return "email"
        if self.profile_url:
            return "profile"
        return "website" if self.website else "post"


class CustomerPost(BaseModel):
    source: str
    source_url: str
    published_at: date | None
    pain_point: str
    score: int
    suggested_message: str
    evidence: list[dict[str, str]]
    segment_id: str | None = None
    score_breakdown: dict[str, object] | None = None


class Customer(BaseModel):
    contact: Contact
    posts: list[CustomerPost] = Field(min_length=1)

    @computed_field
    @property
    def score(self) -> int:
        return max(post.score for post in self.posts)


@dataclass(frozen=True, slots=True)
class Claim:
    """What a profile says about its owner. Enough to search for them, not to trust it."""

    name: str
    company: str | None
    domain: str | None


@dataclass(frozen=True, slots=True)
class Identity:
    """A name and employer that match one public record. Email lookups accept nothing less."""

    name: str
    company: str
    domain: str | None


@dataclass(frozen=True, slots=True)
class WorkEmail:
    email: str
    provider: Literal["hunter", "apollo", "treg"]


type EmailFinder = Callable[[Identity], Awaitable[WorkEmail | None]]


def _words(value: str | None) -> list[str]:
    text = unicodedata.normalize("NFKD", value or "").casefold()
    text = "".join(c for c in text if not unicodedata.combining(c)).strip()
    text = re.sub(r"[\s,]+(?:inc|llc|ltd|limited|gmbh|corp|co)\.?$", "", text)
    return re.findall(r"[^\W_]+", text)


def _same(a: str | None, b: str | None) -> bool:
    """Compare word by word, so Ann Abell is not Anna Bell."""
    return bool(_words(a)) and _words(a) == _words(b)


def web_url(value: str | None) -> str | None:
    text = (value or "").strip().rstrip(".,;:!?")
    if text and "://" not in text:
        text = f"https://{text}"
    try:
        parts = urlsplit(text)
        host = parts.hostname or ""
    except ValueError:
        return None
    if (
        parts.scheme not in ("http", "https")
        or parts.username is not None
        or re.search(r"\s", text)
        or not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z][a-z0-9-]+", host)
    ):
        return None
    if ADDRESS.search(text):
        # A contact link can carry someone's address in its query. Keep the page only.
        text = parts._replace(query="", fragment="").geturl()
    return None if ADDRESS.search(text) else text


def _domain(website: str | None) -> str | None:
    host = (urlsplit(website or "").hostname or "").removeprefix("www.")
    # A subdomain can name anything, so only a company's own domain is a clue.
    own = re.fullmatch(
        r"[a-z0-9-]+\.(?:(?:co|com|net|org|ac)\.[a-z]{2}|[a-z]{2,})", host
    )
    return host if own and not SHARED_HOSTS.search(host) else None


def _email(value: str | None, source: str) -> Fields:
    email = (value or "").strip(WRAPPING + " ").lower()
    if not EMAIL.fullmatch(email) or re.search(
        r"no-?reply|@(?:.+\.)?example\.|\.(?:invalid|test|local)$", email
    ):
        return {}
    return {"email": email, "email_status": "public", "email_source": source}


def _bio_email(bio: str | None, handle: str, name: str | None, source: str) -> Fields:
    """Bios also list agents, cofounders and press. Keep only an address that names its owner."""
    words = _words(name)
    names = {word for word in words if len(word) > 2} | {handle.lower()}
    if len(words) > 1:
        names.add(words[0][0] + words[-1])
    found: list[Fields] = []
    for token in set(re.split(r"[\s|•·;,:()<>\[\]]+", (bio or "").lower())):
        local = token.partition("@")[0]
        if names & {local, *re.findall(r"[a-z0-9]+", local)}:
            found.append(_email(token, source))
    found = [fields for fields in found if fields]
    return found[0] if len(found) == 1 else {}


def _fill(contact: Contact, found: Fields) -> Contact:
    """Add missing facts. What the contact already has always wins."""
    extra = Contact.model_validate(found)
    known = contact.model_dump(exclude_none=True)
    links = list(dict.fromkeys(contact.links + extra.links))
    return Contact.model_validate(
        {**extra.model_dump(exclude_none=True), **known, "links": links}
    )


def _claimed(pattern: re.Pattern[str], text: str) -> str | None:
    match = pattern.search(text)
    # After any quotation mark, or a "they said", the speaker may not be the author.
    if (
        not match
        or QUOTE_MARK.search(text, 0, match.start())
        or REPORTED.search(text, 0, match.start())
    ):
        return None
    return match[1]


def posted_contact(text: str) -> Fields:
    text = " ".join(text.split())
    return {
        **_email(_claimed(POSTED_EMAIL, text), "post"),
        "website": web_url((_claimed(POSTED_SITE, text) or "").strip(WRAPPING)),
    }


async def _fetch[T: BaseModel](
    model: type[T],
    seconds: float,
    method: Literal["GET", "POST"],
    url: str,
    headers: dict[str, str],
    params: dict[str, str] | None = None,
    json: Fields | None = None,
) -> T | None:
    """Every lookup is optional, so any provider failure means no extra facts."""
    try:
        async with asyncio.timeout(seconds), httpx.AsyncClient() as client:
            response = await client.request(
                method, url, headers=headers, params=params, json=json
            )
            response.raise_for_status()
            return model.model_validate_json(response.content)
    except (httpx.HTTPError, TimeoutError, ValueError):
        return None


class _GitHubUser(BaseModel):
    login: str
    type: str
    name: str | None = None
    company: str | None = None
    blog: str | None = None
    email: str | None = None
    bio: str | None = None
    twitter_username: str | None = None


async def github_contact(handle: str) -> Fields:
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", handle):
        return {}
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "first10"}
    # GitHub hides public emails from anonymous calls, which also share 60 requests an hour.
    if token := os.getenv("GITHUB_TOKEN", "").strip():
        headers["Authorization"] = f"Bearer {token}"
    user = await _fetch(
        _GitHubUser,
        GITHUB_TIMEOUT_S,
        "GET",
        f"https://api.github.com/users/{handle}",
        headers,
    )
    if not user or user.type != "User" or user.login.lower() != handle.lower():
        return {}
    company = (user.company or "").strip()
    x_name = user.twitter_username or ""
    return {
        "display_name": user.name,
        "company": company.removeprefix("@") if company.count("@") < 2 else None,
        "website": web_url(user.blog),
        "bio": user.bio,
        "links": [f"https://x.com/{x_name}"] if re.fullmatch(r"\w+", x_name) else [],
        **(
            _email(user.email, "github_profile")
            or _bio_email(user.bio, handle, user.name, "github_profile")
        ),
    }


class _XUrl(BaseModel):
    expanded_url: str | None = None


class _XUrls(BaseModel):
    urls: list[_XUrl] = Field(default_factory=list[_XUrl])


class _XEntities(BaseModel):
    url: _XUrls | None = None


class _XUser(BaseModel):
    username: str
    name: str | None = None
    description: str | None = None
    url: str | None = None
    entities: _XEntities | None = None


def x_contact(handle: str, user: object) -> Fields:
    """Read the user object that X search already returns for each post's author."""
    try:
        profile = _XUser.model_validate(user)
    except ValidationError:
        return {}
    if profile.username.lower() != handle.lower():
        return {}
    urls = (
        profile.entities.url.urls if profile.entities and profile.entities.url else []
    )
    website = web_url(urls[0].expanded_url if urls else profile.url)
    return {
        "display_name": profile.name,
        "bio": profile.description,
        "website": None
        if website and urlsplit(website).hostname == "t.co"
        else website,
        **_bio_email(profile.description, handle, profile.name, "x_profile"),
    }


class _Named(BaseModel):
    name: str | None = None


class _Dates(BaseModel):
    to: str | None = None


class _Job(BaseModel):
    title: str | None = None
    company: _Named | None = None
    dates: _Dates | None = None


class _PersonProperties(BaseModel):
    name: str
    location: str | None = None
    workHistory: list[_Job] = Field(default_factory=list[_Job])


class _PersonEntity(BaseModel):
    id: str
    type: Literal["person"]
    properties: _PersonProperties


class _ExaResult(BaseModel):
    url: str
    entities: list[_PersonEntity] = Field(min_length=1, max_length=1)


class _ExaResults(BaseModel):
    results: list[object]


@dataclass(frozen=True, slots=True)
class Role:
    company: str
    title: str | None


@dataclass(frozen=True, slots=True)
class Person:
    id: str
    name: str
    profile_url: str | None
    location: str | None
    current_roles: tuple[Role, ...]


async def search_people(query: str, limit: int = 5) -> list[Person] | None:
    """Find public profiles through Exa, or return None if it is unavailable.

    A match is a prospect. It is not a lead until a verified post supports it.
    """
    key = os.getenv("EXA_API_KEY", "").strip()
    if not key:
        return None
    # Exa rejects date and excludeDomains filters for this category with a 400.
    body = await _fetch(
        _ExaResults,
        EXA_TIMEOUT_S,
        "POST",
        "https://api.exa.ai/search",
        {"x-api-key": key},
        json={
            "query": query,
            "category": "people",
            "type": "auto",
            "numResults": limit,
        },
    )
    if body is None:
        return None
    people: dict[str, Person] = {}
    for raw in body.results:
        try:
            result = _ExaResult.model_validate(raw)
        except ValidationError:
            continue
        person = result.entities[0]
        roles = tuple(
            Role(job.company.name, job.title)
            for job in person.properties.workHistory
            if job.company and job.company.name and not (job.dates and job.dates.to)
        )
        people.setdefault(
            person.id,
            Person(
                person.id,
                person.properties.name,
                web_url(result.url),
                person.properties.location,
                roles,
            ),
        )
    return list(people.values())


def claimed_identity(contact: Contact) -> Claim | None:
    company, domain = contact.company, _domain(contact.website)
    words = (contact.display_name or "").split()
    joined = "".join(_words(company))
    if (
        not (joined or domain)
        or NOT_EMPLOYERS.fullmatch(joined)
        or not 2 <= len(words) <= 4
        or not all(re.fullmatch(r"[^\W\d_]+(?:['’.-][^\W\d_]+)*\.?", w) for w in words)
    ):
        return None
    keys = ["".join(_words(word)) for word in words]
    employer = {joined, (domain or "").partition(".")[0]}
    if min(len(keys[0]), len(keys[-1])) < 2 or any(
        key in employer or NOT_NAMES.fullmatch(key) for key in keys
    ):
        return None
    return Claim(" ".join(words), company, domain)


def _owns(company: str, domain: str | None) -> bool:
    return "".join(_words(company)) == (domain or "").partition(".")[0].replace("-", "")


async def exa_match(claim: Claim) -> tuple[Person, Role] | None:
    """Trust a claim only if its name and employer both match exactly one current record."""
    matches = [
        (person, role)
        for person in await search_people(
            f"{claim.name} {claim.company or claim.domain}"
        )
        or []
        if _same(person.name, claim.name)
        for role in person.current_roles
        if (
            _same(role.company, claim.company)
            if claim.company
            else _owns(role.company, claim.domain)
        )
    ]
    return matches[0] if len({person.id for person, _ in matches}) == 1 else None


class _Verification(BaseModel):
    status: str | None = None


class _HunterData(BaseModel):
    email: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    company: str | None = None
    domain: str | None = None
    verification: _Verification | None = None


class _HunterResponse(BaseModel):
    data: _HunterData


async def hunter_email(identity: Identity) -> WorkEmail | None:
    key = os.getenv("HUNTER_API_KEY", "").strip()
    if not key:
        return None
    # A personal site is not the employer's domain, so then ask by company instead.
    domain = identity.domain if _owns(identity.company, identity.domain) else None
    body = await _fetch(
        _HunterResponse,
        HUNTER_TIMEOUT_S,
        "GET",
        "https://api.hunter.io/v2/email-finder",
        {"X-API-KEY": key},
        params={
            "full_name": identity.name,
            "verification_status": "valid",
            "max_duration": "3",
            **({"domain": domain} if domain else {"company": identity.company}),
        },
    )
    if not body or not body.data.email or not body.data.verification:
        return None
    found, email = body.data, body.data.email.lower()
    if (
        body.data.verification.status != "valid"
        or not _same(f"{found.first_name} {found.last_name}", identity.name)
        or not _same(found.company, identity.company)
        or email.partition("@")[2] != found.domain
        or (domain and found.domain != domain)
    ):
        return None
    return WorkEmail(email, "hunter")


class _TregMatch(BaseModel):
    email: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    verified: StrictBool | None = None


class _TregResponse(BaseModel):
    output: _TregMatch | None
    metadata: Fields = Field(alias="_treg", default_factory=dict)


async def prospect_email(
    identity: Identity, linkedin_url: str, request_id: str
) -> str | None:
    async with asyncio.timeout(30), httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            "https://treg.to/call/treg.people.email.find:free",
            headers={
                "X-Treg-Token": os.environ["FIRST10_TREG_TOKEN"],
                "Idempotency-Key": request_id,
            },
            json={"linkedin_url": linkedin_url},
        )
        response.raise_for_status()
    result = _TregResponse.model_validate_json(response.content)
    match = result.output
    if (
        not match
        or not match.verified
        or not match.email
        or not match.first_name
        or not match.last_name
    ):
        return None
    # A separate verification verdict takes precedence over the finder.
    check = result.metadata.get("verification")
    if "verification" in result.metadata and (
        not isinstance(check, dict)
        or check.get("checked") is not True
        or check.get("verdict") != "valid"
    ):
        return None
    email = match.email.lower()
    if not EMAIL.fullmatch(email) or not _email(email, "treg"):
        return None
    domain = _domain("https://" + email.partition("@")[2])
    if _same(f"{match.first_name} {match.last_name}", identity.name) and _owns(
        identity.company, domain
    ):
        return email
    return None


async def identify(
    source: str,
    handle: str,
    text: str,
    x_user: object = None,
    find_email: EmailFinder = hunter_email,
) -> Contact:
    """Build a contact from the author's own post and profile. Never raises for a provider."""
    posted = posted_contact(text)
    # A site named in a post is worth showing, but only the profile can identify the person.
    website = posted.pop("website")
    contact = _fill(author_contact(source, handle), posted)
    try:
        async with asyncio.timeout(BUDGET_S):
            if source == "github.com":
                contact = _fill(contact, await github_contact(handle))
            elif source == "x.com":
                contact = _fill(contact, x_contact(handle, x_user))
            # Reddit, Hacker News and forum handles have no published name, so they stop here.
            claim = claimed_identity(contact)
            if claim and (match := await exa_match(claim)):
                person, role = match
                links = [person.profile_url] if person.profile_url else []
                contact = _fill(
                    contact,
                    {"company": role.company, "role": role.title, "links": links},
                )
                identity = Identity(claim.name, role.company, claim.domain)
                if not contact.email and (found := await find_email(identity)):
                    email = _email(found.email, found.provider)
                    if email:
                        contact = _fill(contact, {**email, "email_status": "verified"})
    except Exception as error:  # noqa: BLE001 - an optional lookup must never cost a lead
        log.warning("Contact lookup failed: %s", type(error).__name__)
    return _fill(contact, {"website": website})


def author_contact(source: str, handle: str | None) -> Contact:
    profile = PROFILES.get(source)
    return Contact(
        handle=handle,
        profile_url=profile.format(quote(handle, safe=""))
        if profile and handle
        else None,
    )


PACKED = ("evidence", "segment_id", "score_breakdown", "contact")


def pack_evidence(lead: Mapping[str, object]) -> Fields:
    """Store the newer lead fields inside leads.evidence, so no migration is needed."""
    row = dict(lead)
    if any(key in row for key in PACKED[1:]):
        row["evidence"] = {key: row.pop(key) for key in PACKED if key in row}
    return row


def unpack_evidence(row: Mapping[str, object]) -> Fields:
    saved = row.get("evidence")
    if not isinstance(saved, Mapping) or "evidence" not in saved:
        return dict(row)
    return {**row, **{key: saved[key] for key in PACKED if key in saved}}


def hide_emails(value: object) -> object:
    """Copy JSON for a reader without a login. reach_via still says that an email exists."""
    match value:
        case str():
            return ADDRESS.sub("[email hidden]", value)
        case list():
            return [hide_emails(item) for item in cast(list[object], value)]
        case dict():
            return {
                key: None
                if key in ("email", "email_status", "email_source")
                else hide_emails(item)
                for key, item in cast(Fields, value).items()
            }
        case _:
            return value


def group_customers(leads: Iterable[Mapping[str, object]]) -> list[Customer]:
    """Collapse unpacked leads by account. People are never merged on a shared name."""
    ranked = sorted(
        ((CustomerPost.model_validate(lead), lead) for lead in leads),
        key=lambda pair: (-pair[0].score, pair[0].source_url),
    )
    # Strongest first, so the best post wins each contact field and sets the order.
    groups: dict[tuple[str, str], Customer] = {}
    for post, lead in ranked:
        author = lead.get("author")
        handle = author if isinstance(author, str) and author else None
        contact = _fill(
            author_contact(post.source, handle),
            Contact.model_validate(lead.get("contact") or {}).model_dump(),
        )
        key = (post.source, handle.casefold() if handle else post.source_url)
        if known := groups.get(key):
            known.contact = _fill(known.contact, contact.model_dump())
            if all(post.source_url != other.source_url for other in known.posts):
                known.posts.append(post)
        else:
            groups[key] = Customer(contact=contact, posts=[post])
    return list(groups.values())
