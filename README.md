# First10

**Who's already asking for what you're building?**

First10 finds a founder's first 10 potential customers from real public posts. Describe your startup in a sentence. An agent proposes 2–4 customer segments, searches the communities those people use and ranks up to 10 checked posts from people describing the problem you solve. Each result links to the original post, quotes the author's words and suggests a question to open the conversation.

**Live:** https://first10-ten.vercel.app

Try: *"I built an API that returns reliable structured JSON from different AI models, including after tool calls, so developers don't have to handle each model's quirks."*

## How it works

- **Planner:** proposes customer segments, sources and search queries.
- **Researchers:** up to 4 run in parallel, search the public web (Reddit, HN, GitHub, and X when its credentials are set) and extract posts.
- **Checks in code:** every quote must appear in the source page, so leads and quotes are never invented. Search limits are enforced in code.
- **Ranking:** 50% explicit signals, 30% semantic similarity, 20% urgency and customer fit. A score prioritizes interviews. It doesn't predict a purchase.

Stack: Deep Agents (LangGraph) + FastAPI on Railway, Next.js on Vercel, Supabase Postgres, models through OpenRouter, Parallel for search.

## Run locally

Copy `backend/.env.example` to `.env` at the repo root and fill in the keys.

```sh
# Backend
cd backend
uv sync
uv run pytest -q
uv run --env-file ../.env python agent.py "<startup idea>"

# Frontend
cd frontend
bun install
bun run dev
```

Docs: [spec](docs/SPEC.md) · [tech stack](docs/TECH_STACK.md) · [demo](docs/DEMO.md)
