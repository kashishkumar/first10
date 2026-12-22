# First10: tech stack

Product and scope: [SPEC.md](SPEC.md)

| Part | Choice | Status |
|---|---|---|
| Agent harness | Deep Agents (Python) | Decided |
| Agent runtime | LangGraph, installed with Deep Agents | Decided |
| Database | Supabase Postgres | Decided |
| Backend | FastAPI, Pydantic | Proposed |
| Live progress | Server-Sent Events | Proposed |
| Frontend | Next.js, Tailwind, shadcn/ui | Proposed |
| Hosting | Railway (backend), Vercel (frontend) | Proposed |
| Model | Chosen per run from the `Model` list in `agent.py`, through OpenRouter. Default: Claude Sonnet 5.6 | Decided |
| Web search and extraction | Parallel | Implemented in the CLI |
| X search | Composio `TWITTER_RECENT_SEARCH`, read only | P0. Local access verified. Backend integration pending. |
| Customer conversations, Product Hunt and other dedicated integrations | After the hackathon | P2 |

## Target architecture

```mermaid
flowchart TB
    UI["Next.js on Vercel<br/>input, live progress, lead cards"]
    subgraph API["FastAPI on Railway"]
        R["Sessions, SSE, replay"]
        subgraph AG["Deep Agents"]
            P["Planner<br/>profile, sources, queries"]
            subgraph RS["Up to 4 researchers"]
                S["search_web<br/>2 queries each"] --> E["extract_pages<br/>3 posts each"]
                E --> L["save_lead<br/>verify author text and score"]
            end
            P -- "task" --> RS
        end
        R --> P
    end
    LLM["Chosen model<br/>through OpenRouter"]
    PAR["Parallel API<br/>public web"]
    TW["Composio<br/>recent public X posts"]
    DB[("Supabase<br/>research_sessions, leads")]
    UI -- "POST /research" --> R
    R -- "SSE: progress, source, lead, done" --> UI
    P <--> LLM
    RS <--> LLM
    S <--> PAR
    S <--> TW
    E <--> PAR
    R <--> DB
```

## X search for launch

Give one researcher X as its source. The backend calls only `TWITTER_RECENT_SEARCH` through the configured Composio connection. Keep the tool name and account fixed on the server. Never expose a generic Composio executor to the agent.

Search the last seven days using the customer’s vocabulary. Exclude reposts. Request `author_id` and `created_at` in `tweet_fields`, expand `author_id` and join it to the returned username. Build `https://x.com/{username}/status/{id}` from those fields. Deduplicate by post ID, including links returned by Parallel.

Keep the original post text in the run. When the agent selects an X result, reuse that text for quote verification and charge one of the 12 shared evidence slots. Never concatenate replies or quoted posts. Skip results missing the author, post ID or usable text. Stream verified results without waiting for the slowest source.

The local CLI returned ten posts with IDs, author IDs and timestamps in a read-only check. This verifies access only. Confirm a real lead through the deployed backend and test that a failed X query leaves web results intact.

## Skills

Markdown instructions in `backend/skills`, put straight into the prompts. Reading them as files cost an extra model call.

| Skill | Used by | Produces |
|---|---|---|
| `customer-profiling` | Planner | Buyer, user, pains, alternatives, their vocabulary |
| `source-discovery` | Planner | Chosen and skipped sources with reasons, plus queries |
| `lead-qualification` | Researcher | Signals with supporting quotes, or a rejection |
| `conversation-starter` | Researcher | A short, specific, non-salesy opening |

## Researchers

The planner picks the sources and starts one `researcher` sub-agent for each, in a single step. Each one searches, reads and saves leads by itself, so leads arrive as each source finishes. All share the run's query, page and lead limits.

Searches already ran in parallel before this. The slow part was one model writing up every lead. Same idea, one run each on Dec 21:

| Model | One agent: first lead / total | Researchers: first lead / total |
|---|---|---|
| Claude Sonnet 5.6 | 44 s / timed out at 45 s | 21 s / 33 s |
| Claude Haiku 5.5 | 30 s / 40 s | 24 s / 29 s |

## Tools

Plain Python functions. No MCP for P0.

| Tool | Does |
|---|---|
| `save_plan` | Records the profile, chosen sources and reasons |
| `search_web` | Searches X and the web within one query budget |
| `extract_pages` | Gets web page text and dates or reuses the selected X post |
| `save_lead` | Checks quotes, calculates the score, removes duplicates, saves, emits the lead event |

Query, page and time limits live inside the tools, so the model cannot exceed them.

## Sandbox

Not needed: the agent never runs generated code. The default Deep Agents backend gives it no shell tool. Do not use `LocalShellBackend`, which runs commands directly on the host.

## Environment variables

Backend only, except the last one:

- `OPENROUTER_API_KEY`
- `PARALLEL_API_KEY`
- `COMPOSIO_API_KEY` and `COMPOSIO_X_CONNECTED_ACCOUNT_ID` (proposed backend settings for X)
- `SUPABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY`
- `FRONTEND_ORIGIN` (for CORS)
- `NEXT_PUBLIC_API_URL` (frontend)

T3 Code's connected tools do not carry over to the deployed app. It needs its own keys. Turn on Row Level Security for both tables with no public policies, since only the backend reads them.

## Tooling

`uv` and `ruff` for Python, `bun` for the frontend.

## Left out

LangSmith, Redis, vector database, login, local models. Add only if P0 is finished.
