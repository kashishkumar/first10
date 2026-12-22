import os
from collections.abc import Mapping

import httpx


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=os.environ["SUPABASE_URL"].rstrip("/") + "/rest/v1/",
        headers={"apikey": os.environ["SUPABASE_SERVICE_ROLE_KEY"]},
    )


async def create_session(startup_description: str, model: str) -> str:
    async with _client() as client:
        response = await client.post(
            "research_sessions",
            params={"select": "id"},
            json={"startup_description": startup_description, "model": model},
            headers={"Prefer": "return=representation"},
        )
        return response.raise_for_status().json()[0]["id"]


async def _update(id: str, fields: dict[str, object]) -> None:
    async with _client() as client:
        response = await client.patch(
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
    async with _client() as client:
        response = await client.post(
            "leads",
            params={"on_conflict": "session_id,source_url"},
            json={**lead, "session_id": id},
            headers={"Prefer": "resolution=ignore-duplicates"},
        )
        response.raise_for_status()


async def finish_session(id: str, status: str) -> None:
    await _update(id, {"status": status})


async def get_session(id: str) -> dict[str, object] | None:
    async with _client() as client:
        response = await client.get(
            "research_sessions",
            params={
                "id": f"eq.{id}",
                "select": "*,leads(*)",
                "leads.order": "score.desc,created_at.asc,id.asc",
            },
        )
        rows = response.raise_for_status().json()
        return rows[0] if rows else None
