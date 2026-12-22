# First10 implementation plan

**Dec 21, 2026 · Submit the production link by 7:30 PM PT.** Target 7:15 PM for submission and reserve 15 minutes for fixes.

A founder enters an idea or product description. First10 compares customer segments and streams up to ten verified public posts ranked by hybrid intent score. Every card shows the author’s words, a source and a draft question suited to the founder’s stage. Only the founder can send it.

Read the [product spec](SPEC.md), [tech stack](TECH_STACK.md), [judging criteria](../criteria.md) and [repository instructions](../AGENTS.md). Linear holds the live checklists, test results and handoffs. This document records the plan and interfaces for five separate T3 Code chats.

## Starting point

The existing [CLI](../backend/agent.py) uses Deep Agents, OpenRouter, Parallel and four prompt skills. It already emits progress and scored leads. The [tests](../backend/tests/test_agent.py) cover basic scoring, quote matching, duplicate handling and some failure paths. The original checks match quotes against a whole page and award recency to future dates. Both need regression tests.

The [Supabase migration](../supabase/migrations/20261222013053_create_research_tables.sql) exists. Verify its remote state before applying it. The setup notes report an existing Railway service and a successful local X access check. Verify backend credentials, Vercel sign-in and remaining model credit before live testing. Never expose secret values or raise spending limits as part of setup.

## Shared segmentation and ranking design

Use the [segment rules](SPEC.md#customer-segmentation), [hybrid formula](SPEC.md#hybrid-intent-ranking) and [payload definitions](TECH_STACK.md#segmentation-and-ranking) across research, storage, API and UI. Preserve existing event names and fields.

- The planner proposes 2–4 segments and covers each within the eight-query budget. Researchers select at most one evidence-backed segment per lead. An unknown audience or stage must not block an idea-only search.
- Reuse qualification for urgency, purchase readiness and fit. Select and test an embedding provider before launch. Compute the 50% explicit, 30% semantic and 20% contextual score in Python after verification.
- Add segments to profile progress and `segment_id` and `score_breakdown` to lead events and replay. Persist the extras in existing JSONB fields. Check that the live and saved rankings agree, including canonical URL tie breaks.
- Test the worked score of 73, missing embeddings (74, partial), genuine zero similarity (52, full), duplicate signals, unsupported context and uncertain assignments. Compare the first three results per evaluation idea with manual judgments and measure time to first lead.
- On the results screen show All leads, segment counts and means, and expandable scores. Verify filters leave totals unchanged and that insufficient data, partial results and unresolved ties suppress the recommendation.

### Live and replay fields

| Live field | Content | Replay |
| --- | --- | --- |
| `progress.profile` | `problem_statement` and `segments[]`. Each segment has `id`, `label`, `buyer`, `user`, `pain`, `workaround` and two string lists, `vocabulary` and `communities`. | `customer_profile` |
| Query progress | `search`, `site`, `segment_id` | `research_plan.queries[]` |
| `lead.segment_id` | A segment ID or null for unclassified leads | Same field on each saved lead |
| `lead.score_breakdown` | `explicit`, `semantic`, `context` on a 0–100 scale, `mode`, `weights` and `embedding_model` | Same field on each saved lead |

Use fractional weights keyed by component. Full scores use 0.5, 0.3 and 0.2. Partial scores use 5/7, 0 and 2/7 with `semantic: null`. The embedding model ID can be null. A partial run can contain full scores. An older session without these fields should still show its original evidence and score.

IND-165 emits these fields. IND-166 packs the new lead fields into the existing evidence JSONB column and restores the public evidence list on read. IND-167 tests streaming and replay together before deploying the combined agent and storage changes. IND-168 uses the same comparison logic in both views.

## Separate T3 Code chats

Use one worktree per issue, starting from the same base. Read the issue and comments first. Keep changes inside its scope and record test evidence and handoffs there. If a worktree lacks this uncommitted plan, use the issue brief or the main checkout.

| Ticket | Owns | Starting condition |
| --- | --- | --- |
| [IND-164](https://linear.app/indie-kashish/issue/IND-164/first10-add-read-only-x-search-through-composio) | Read-only X search | Start with adapter tests. |
| [IND-165](https://linear.app/indie-kashish/issue/IND-165/first10-verify-leads-enforce-search-limits-and-pass-the-search-gate) | Research quality and search gate | Start with existing web tests. Integrate IND-164 for the full run. |
| [IND-166](https://linear.app/indie-kashish/issue/IND-166/first10-persist-research-sessions-and-leads-in-supabase) | Supabase storage | Start with the existing migration. |
| [IND-167](https://linear.app/indie-kashish/issue/IND-167/first10-stream-research-through-fastapi-and-deploy-to-railway) | FastAPI, streaming and Railway | Start with event fixtures and storage doubles. |
| [IND-168](https://linear.app/indie-kashish/issue/IND-168/first10-build-the-live-results-and-replay-ui-deploy-and-rehearse-the) | Frontend, deployment and demo | Wait for IND-165 to pass the search gate. Then use recorded events until Railway is ready. |

**Integration order.** Combine IND-164 with IND-165 to test real search. Combine that result and IND-166 with IND-167 to deploy the API. IND-168 supplies the Vercel origin to IND-167 for CORS and owns the final browser checks. No chat should edit another chat's files to unblock itself. Agree on interface changes in the affected tickets first.

### IND-164 · Read-only X search

**Files** · `backend/x_search.py` and `backend/tests/test_x_search.py`.

Expose async search_x(query: str) -> `list[XPost]` | None. XPost fields are id, author (username), url, text and published_at (date). Return `[]` for zero hits, None for unavailable. IND-165 can use fixtures until the adapter lands.

1. Verify the two Composio backend settings are available without revealing values. Never expose a generic executor, account selector or send tool.
2. Call only TWITTER_RECENT_SEARCH for the last seven days. Exclude reposts, expand author_id and request created_at.
3. Join author IDs to usernames, keep only the author’s own text, skip missing fields, build canonical status links and deduplicate by post ID.
4. Test missing authors, quoted posts, duplicate IDs, empty results, timeouts and failed requests. Check a returned link and hand a verified example to IND-165.

**Acceptance** · A real read-only query returns usable public posts with attributable text and working links. Tests distinguish no hits from an outage and reject incomplete posts.

### IND-165 · Research quality and search gate

**Files** · `backend/agent.py`, `backend/skills/`, `backend/evals/` and `backend/tests/test_agent.py`.

**Architecture check** · The Deep Agents planner uses the customer profiling and source discovery skills to call `save_plan` and delegate one `task` per source concurrently. Each researcher uses the lead qualification and conversation starter skills and decides which results to read and submit through `search_web`, `extract_pages` and `save_lead`. Python enforces each source's cumulative budget, author attribution and scoring inside the tools.

Verify this in a run trace. Check the parent task calls, distinct researcher contexts, overlapping searches and the tool calls that produced each accepted lead. Check that a repeated call cannot take another source's allowance. Record time to the first verified lead separately from these checks.

Keep run(startup, emit, model) and existing progress/source/lead payloads stable for IND-167. Await x_search.search_x(query) from IND-164. It returns a list of XPost(id, author, url, text, published_at), `[]` on zero hits or None on outage.

1. Run the baseline checks. Review current Deep Agents docs before changing skill wiring. Map segment queries to X plus 2–3 relevant web sources and search concurrently.
2. Enforce 4 researchers, 2 queries and 3 full posts per researcher, 8 queries, 12 posts, 10 leads and 45 seconds per run. Deduplicate X IDs across providers and reuse X text.
3. Verify every quote against isolated author text. Test misattributed replies, closed or solved requests, ads, duplicates and future dates. Assign the segment, compute the hybrid score and draft a specific opener.
4. Emit verified leads immediately. Preserve partial results on timeout. Distinguish X unavailable from zero hits and test failure in either direction.
5. Run all three ideas in backend/evals/ideas.jsonl. Check different web sources for developer and nontechnical ideas. Report pass or fail to IND-168. If the gate fails, narrow to developer tools or change provider and retest before UI work.

**Acceptance** · At least 2 of 3 evaluation ideas each return 3 or more real, relevant posts. Record per-idea counts, URLs, sources and time to first verified lead. Regression tests cover attribution, scoring, limits and outages.

### IND-166 · Supabase storage

**Files** · `backend/storage.py`, `backend/tests/test_storage.py` and `supabase/migrations/`.

Expose async create_session(startup_description, model) -> str, save_plan(id, customer_profile, research_plan), save_lead(id, lead), finish_session(id, status) and get_session(id) -> dict | None. Use JSON-compatible objects. Return the session fields with a leads array sorted by descending score. IND-167 owns HTTP and event handling.

1. Check the migration in supabase/migrations against the first10 project only. The tables may already exist. Apply missing schema once and verify grants and RLS.
2. Persist model, profile, plan, evidence, drafts and running, done, partial or failed status. Enforce uniqueness by session and source URL.
3. Test replay ordering, missing sessions and duplicate writes locally. Verify backend CRUD and denied public access against first10. Clean up only the test records created here.
4. Report migration state and round-trip evidence to IND-167. Never expose backend credentials or use the account token in app code.

**Acceptance** · A backend round trip creates, updates, reads and deletes an isolated test session with ranked leads. Duplicate URLs are prevented and public reads and writes are denied on both tables.

### IND-167 · FastAPI, streaming and Railway

**Files** · `backend/api.py`, `backend/tests/test_api.py`, backend deployment configuration and Railway.

Use `agent.run(startup, emit, model)` and IND-166’s async create_session(description, model), save_plan(id, profile, plan), save_lead(id, lead), finish_session(id, status), get_session(id). POST /research returns {id}. GET /research/{id}/events emits named SSE progress, source and lead events using the agent payloads, then done {status} or error {message}. GET /research/{id} returns session fields plus leads in descending score order.

1. Validate input and allowed models. Start a background session and buffer events so an early result survives a late SSE connection.
2. Persist profile, sources, queries, leads and final status. Test ordering, unknown IDs, errors, timeouts, late subscribers and replay with zero provider calls.
3. Verify the existing first10/api Railway service in US East. Configure backend-only environment variables and FRONTEND_ORIGIN. Never deploy SUPABASE_ACCESS_TOKEN.
4. Run a live API smoke test, share the Railway URL with IND-168 and verify CORS with the final Vercel URL. Confirm failure isolation and a verified X result with IND-165.

**Acceptance** · The Railway API starts a real run, streams verified leads before completion, preserves partial results and returns saved sessions without another search. Invalid models are rejected and the Vercel origin works.

### IND-168 · Frontend, deployment and demo

**Files** · `frontend/` and Vercel.

IND-167 provides POST /research with startup_description and optional model returning {id}. GET /research/{id}/events uses named SSE progress, source, lead, done {status} and error {message} events. GET /research/{id} returns session fields plus ranked leads. Use only NEXT_PUBLIC_API_URL on the client.

1. After the gate passes, build one Next.js screen with Bun, Tailwind and shadcn/ui. Add idea input, model selection, concise progress and expandable sources, queries and rejections.
2. Stream and rank quote-first cards with author, date, reason, signals, score, Open original post and Copy conversation starter. Cover empty, unavailable, partial and error states. Never send messages.
3. Deploy to Vercel, exchange URLs with IND-167 and verify the production flow. Test with three founders. Check a new idea returns at least three genuine leads and a live run yields a verified X link.
4. Measure submit to first verified card over three live runs, targeting 15 seconds or less. Check source variation, attribution, closed requests and both outage directions with IND-165 and IND-167.
5. Save two connected runs using a founder and their product. Confirm Previous run is visible and replay makes zero searches. Recheck source posts, rehearse within 60 seconds and prepare the submission link by 7:15 PM PT.

**Acceptance** · The deployed site passes every Done when check in docs/SPEC.md. Record the live URL, three timings, two clearly labeled replay links, evidence of working sources and a timed 60-second rehearsal.

## Milestones and release checks

These are target times in Pacific time. Work can overlap as described above.

| Target | Checkpoint |
| --- | --- |
| 6:00 PM | Run [three ideas](../backend/evals/ideas.jsonl) covering AI agent testing, restaurant scheduling and family eldercare. Require three genuine relevant posts each for at least two ideas before starting UI work. |
| 6:20 PM | Confirm storage round trip, streaming API, model validation and a live Railway search. |
| 6:45 PM | Open the Vercel site and verify the first lead appears while research continues. |
| 7:00 PM | Complete the [deployed acceptance checks](SPEC.md#done-when) with three founders. Save two connected sessions and report actual timings. |
| 7:15 PM | Recheck original links and open requests. Rehearse and submit the production link. |
| 7:30 PM | Confirm submission before the hard stop. |

Use `uv run pytest -q`, `uv run ruff check .`, `uv run ruff format --check .` and `uv run pyright` on the relevant backend modules from `backend/`. Run the frontend's Bun lint, type and production build checks. Use controlled fixtures for automated failure tests and real verified posts for the demo. Keep all search tools read-only.

## 60-second demo

| Time | Action |
| --- | --- |
| 0–8 s | Ask who will buy the product a founder just built. |
| 8–18 s | Open the first saved run, visibly labeled “Previous run”. |
| 18–30 s | Open a founder's post and explain where they got stuck finding customers. |
| 30–45 s | Select a segment in the second saved run. Open the strongest matching request and read the author's words. |
| 45–55 s | Show the specific draft question. Leave sending to the founder. |
| 55–60 s | Close with the first ten conversations. Keep live input ready for questions. |

Use manual entry for the second idea. Only after P0 passes, consider the editable “Find customers for this startup” shortcut, then recurring pain summaries. Defer conversation uploads and dedicated integrations until after the hackathon.
