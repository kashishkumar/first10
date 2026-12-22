# First10: tech stack

Product and scope: [SPEC.md](SPEC.md)

| Part | Choice | Status |
|---|---|---|
| Agent harness | Deep Agents (Python) | Decided |
| Agent runtime | LangGraph, installed with Deep Agents | Decided |
| Database | Supabase Postgres | Decided |
| Backend | FastAPI, Pydantic | Implemented, deployed on Railway |
| Live progress | Server-Sent Events | Implemented (buffered named SSE) |
| Frontend | Next.js, Tailwind, shadcn/ui | Implemented, deployed on Vercel (`https://first10-ten.vercel.app`) |
| Hosting | Railway (backend), Vercel (frontend) | Live (Railway US East, Vercel) |
| Model | Chosen per run from the `Model` list in `agent.py`, through OpenRouter. Default: Claude Sonnet 5.6 | Decided |
| Web search and extraction | Parallel | Implemented (unrestricted public web + layout parsers for Reddit, HN, GitHub, AgingCare) |
| X search | Composio `TWITTER_RECENT_SEARCH`, read only | Adapter implemented; live credentials in progress |
| Customer segmentation | Planner proposes groups, researchers assign them during qualification | Implemented |
| Hybrid intent ranking | Python rules, `openai/text-embedding-3-small` via OpenRouter, and LLM judgments | Implemented |
| Customer-first model, contact enrichment, customer conversations and dedicated integrations | After the hackathon | P2 |

## Target architecture

```mermaid
flowchart TB
    UI["Next.js on Vercel<br/>input, live progress, lead cards"]
    subgraph API["FastAPI on Railway"]
        R["Sessions, SSE, replay"]
        subgraph AG["Deep Agents"]
            P["Planner<br/>2–4 segments, sources, queries"]
            subgraph RS["Up to 4 researchers"]
                S["search_web<br/>2 queries each"] --> E["extract_pages<br/>3 posts each"]
                E --> L["save_lead<br/>verify quotes and segment fit"]
            end
            P -- "task" --> RS
        end
        R --> P
        L --> H["Python hybrid ranking<br/>50% signals, 30% similarity, 20% context"]
        H --> R
    end
    LLM["Chosen model<br/>through OpenRouter"]
    PAR["Parallel API<br/>public web"]
    TW["Composio<br/>recent public X posts"]
    EMB["Text embeddings"]
    DB[("Supabase<br/>research_sessions, leads")]
    UI -- "POST /research" --> R
    R -- "SSE: progress, source, lead, done" --> UI
    P <--> LLM
    RS <--> LLM
    S <--> PAR
    S <--> TW
    E <--> PAR
    H <--> EMB
    R <--> DB
```

## Context and data sources

| Input | Source | What it supports |
|---|---|---|
| Startup description | Founder | The problem to solve, any audience constraints and optional stage or company context. The planner infers candidate segments. |
| Public web posts | Parallel search and extraction across Reddit, GitHub issues, Hacker News and relevant forums | Search snippets identify candidates. Only isolated author text supports a quote. Check publication date and whether the problem is still open. |
| Public X posts | Composio recent search, read only | Author text, username, post ID, timestamp and permalink |
| Saved sessions | Supabase | Replay the original evidence and scores without another search |

Contextual intent comes from the author’s own words. A stated deadline supports urgency. Comparing paid plans or seeking a replacement within a budget supports purchase readiness. A description of the author’s work or workflow supports segment fit. Do not infer these from likes, follower counts, a community name or a model’s prior knowledge. Private messages, email and CRM data are outside the launch scope.

The request still takes `startup_description` and an optional model. No stage selector or company lookup is required. Extract public search terms from the problem and workflow. Keep the founder’s traction and private details out of queries. Use the stated stage to choose a truthful opener and never invent a launch, demo or paying customer.

## Segmentation and ranking

The integrated backend implements this path (on the `feat/ind-*` worktree branches, pending merge to `main`). See [the scoring formula](SPEC.md#hybrid-intent-ranking) for the weights, point values and fallback.

1. **Plan once.** Save a shared `problem_statement` and `segments[]` in `customer_profile`. Each segment has a stable ID, label, buyer, user, pain, workaround, vocabulary and communities. Map each query in `research_plan` to a source and segment ID. Cover every segment while sharing the eight queries across four researchers.
2. **Qualify once.** Pass the proposed segments to each researcher. In the existing qualification call, return one `segment_id` or null, explicit signals and the three context flags with quote references. Validate IDs against the plan. If fit lacks evidence, clear the assignment and award no fit points. Reject invalid quotes and unresolved attribution before scoring.
3. **Score in Python.** Embed the shared problem once per run. Compare it with each verified author’s post using the same embedding model. Exclude replies, navigation and generated drafts. Compute cosine similarity in memory. Missing, non-finite or zero-length vectors trigger the partial formula. Keep valid zero similarity distinct from missing data. No vector database or extra chat call is needed.
4. **Persist and stream.** Keep the existing integer `score` and public `evidence` list. Add `segment_id` and `score_breakdown` to lead payloads. The breakdown includes `explicit`, `semantic` (nullable), `context`, `mode` (full or partial), effective weights and embedding model ID. Store these alongside the quote list inside the existing `leads.evidence` JSONB object. Unpack it into the same response shape on replay. Do not persist vectors.
5. **Compare groups.** Derive segment counts and means from the full deduplicated result set before applying a display filter. Follow the [comparison rules](SPEC.md#customer-segmentation) for small samples and ties. Replay uses the original assignments and scores.

## X search for launch

Give one researcher X as its source. The backend calls only `TWITTER_RECENT_SEARCH` through the configured Composio connection. Keep the tool name and account fixed on the server. Never expose a generic Composio executor to the agent.

Search the last seven days using the customer’s vocabulary. Exclude reposts. Request `author_id` and `created_at` in `tweet_fields`, expand `author_id` and join it to the returned username. Build `https://x.com/{username}/status/{id}` from those fields. Deduplicate by post ID, including links returned by Parallel.

Keep the original post text in the run. When the agent selects an X result, reuse that text for quote verification and charge one of the 12 shared evidence slots. Never concatenate replies or quoted posts. Skip results missing the author, post ID or usable text. Stream verified results without waiting for the slowest source.

The local CLI returned ten posts with IDs, author IDs and timestamps in a read-only check. This verifies access only. Confirm a real lead through the deployed backend and test that a failed X query leaves web results intact.

## Skills

Markdown instructions in `backend/skills`, put straight into the prompts. Reading them as files cost an extra model call.

| Skill | Used by | Produces |
|---|---|---|
| `customer-profiling` | Planner | Shared problem and 2–4 distinct customer segments |
| `source-discovery` | Planner | Chosen and skipped sources with reasons, plus segment-specific queries |
| `lead-qualification` | Researcher | Primary segment, explicit and contextual signals with quotes, or a rejection |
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
| `save_plan` | Records segments, source choices and query assignments |
| `search_web` | Searches X and the web within one query budget |
| `extract_pages` | Gets web page text and dates or reuses the selected X post |
| `save_lead` | Verifies author evidence and segment ID, deduplicates, computes the hybrid score and emits the lead with its breakdown |

Query, page and time limits live inside the tools, so the model cannot exceed them.

## Sandbox

Not needed: the agent never runs generated code. The default Deep Agents backend gives it no shell tool. Do not use `LocalShellBackend`, which runs commands directly on the host.

## Environment variables

Backend only, except the last one:

- `OPENROUTER_API_KEY`
- `PARALLEL_API_KEY`
- `COMPOSIO_API_KEY` and `COMPOSIO_X_CONNECTED_ACCOUNT_ID` (backend settings for read-only X search)
- `SUPABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY`
- `FRONTEND_ORIGIN` (for CORS)
- `NEXT_PUBLIC_API_URL` (frontend)

T3 Code's connected tools do not carry over to the deployed app. It needs its own keys. Turn on Row Level Security for both tables with no public policies, since only the backend reads them.

## Tooling

`uv` and `ruff` for Python, `bun` for the frontend.

## Customer-first model (P2, after the hackathon)

For the hackathon, `leads` is keyed per post (`session_id` + `source_url`) with `author` as a platform handle. After the hackathon, invert the model so **customers** are first-class and **posts** are attached evidence metadata:

1. **Public contact extraction (verified only, no guessed emails):**
   - **X:** Request `user_fields: ["name", "description", "url"]` in `TWITTER_RECENT_SEARCH` (same request, no extra credits) and extract any public email or site from the bio/post.
   - **GitHub:** Fetch `GET https://api.github.com/users/{author}` (short fail-open timeout) for public `name`, `email`, `blog`, `bio` and `company`.
   - **Reddit, Hacker News, AgingCare:** Store `handle` and `profile_url`, plus any email or personal URL the author posted themselves. Keep anonymous handles unenriched unless a verified link resolves identity.
2. **Exa People Search (`EXA_API_KEY`):** Use Exa’s people search (`https://exa.ai/blog/ai-people-search-how-it-works`, `/search` with `category: "people"`) to find and resolve real customer profiles (name, role, company, profile links) from verified identity clues or segment criteria — never guessing matches for purely anonymous handles.
3. **Zero-migration stepping stone:** Pack a `contact` object (`display_name`, `handle`, `profile_url`, `email`, `website`, `bio`, `reach_via`) inside `leads.evidence` JSONB and render customer identity and contact actions above the supporting quote.
4. **Email enrichment API (Hunter / Apollo / `treg`):** When a customer has a verified real name plus a company or domain (from X, GitHub, Exa People Search, or a linked site), call a work-email enrichment provider (`Hunter`, `Apollo`, or `treg`) to resolve and verify a work email, storing the provider and verification status alongside the contact. Skip enrichment for anonymous handles (e.g. Reddit/HN without a linked identity) rather than guessing.
5. **Full schema:** Split `leads` into `customers` and `customer_posts`, and deduplicate the same person across platforms so multiple posts strengthen one customer record.

## Left out

LangSmith, Redis, vector database, login, local models. Add only if P0 is finished.
