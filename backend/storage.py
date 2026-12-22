import asyncio
import os
from collections.abc import Mapping

import httpx

_EVIDENCE_FIELDS = ("evidence", "segment_id", "score_breakdown")
_pool: tuple[asyncio.AbstractEventLoop, object, httpx.AsyncClient] | None = None


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1/",
        headers={"apikey": os.environ["SUPABASE_SERVICE_ROLE_KEY"]},
        timeout=10.0,
    )


def _get_client() -> httpx.AsyncClient:
    global _pool
    loop = asyncio.get_running_loop()
    if _pool is not None:
        pool_loop, factory, client = _pool
        if pool_loop is loop and factory is _client and not client.is_closed:
            return client
    client = _client()
    _pool = (loop, _client, client)
    return client


async def close() -> None:
    global _pool
    if _pool is not None:
        _, _, client = _pool
        _pool = None
        if not client.is_closed:
            await client.aclose()


async def create_session(startup_description: str, model: str) -> str:
    response = await _get_client().post(
        "research_sessions",
        params={"select": "id"},
        json={"startup_description": startup_description, "model": model},
        headers={"Prefer": "return=representation"},
    )
    return response.raise_for_status().json()[0]["id"]


async def _update(id: str, fields: dict[str, object]) -> None:
    response = await _get_client().patch(
        "research_sessions",
        params={"id": f"eq.{id}", "select": "id"},
        json=fields,
        headers={"Prefer": "return=representation"},
    )
    if not response.raise_for_status().json():
        raise LookupError("Research session not found")


async def save_plan(id: str, customer_profile: object, research_plan: object) -> None:
    await _update(
        id, {"customer_profile": customer_profile, "research_plan": research_plan}
    )


async def save_lead(id: str, lead: Mapping[str, object]) -> None:
    row = dict(lead)
    if "score_breakdown" in row or "segment_id" in row:
        row["evidence"] = {key: row.pop(key) for key in _EVIDENCE_FIELDS}
    response = await _get_client().post(
        "leads",
        params={"on_conflict": "session_id,source_url"},
        json={**row, "session_id": id},
        headers={"Prefer": "resolution=ignore-duplicates"},
    )
    response.raise_for_status()


async def finish_session(id: str, status: str) -> None:
    await _update(id, {"status": status})


async def get_session(id: str) -> dict[str, object] | None:
    response = await _get_client().get(
        "research_sessions",
        params={
            "id": f"eq.{id}",
            "select": "*,leads(*)",
        },
    )
    rows = response.raise_for_status().json()
    if not rows:
        return None
    session = rows[0]
    # Database collation may differ from the agent's ordinal URL order.
    session["leads"].sort(key=lambda lead: (-lead["score"], lead["source_url"]))
    for lead in session["leads"]:
        saved = lead["evidence"]
        if isinstance(saved, dict) and "evidence" in saved:
            lead.update({key: saved[key] for key in _EVIDENCE_FIELDS if key in saved})
    return session
