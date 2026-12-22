# First10: spec

**Who’s already asking for what you’re building?**

Hackathon: The Founder Wishlist, Dec 21 2026, 90 Gold St, SF. Build 5:00–7:30 PM, submit the link by 7:30, 60-second demo. Scored on [criteria.md](../criteria.md). Everything is built on the night.

Stack and setup: [TECH_STACK.md](TECH_STACK.md)

## Problem

Founders can build a product quickly but struggle to find people who need it. Those people are often already describing the problem in public.

## Product

The founder describes their startup in a sentence. First10 proposes 2–4 customer segments, searches the communities they use and ranks up to 10 verified posts. The founder can see which group to interview first, what its members struggle with and the evidence behind each match.

**Demo goal** — Use First10 to find a founder struggling to get customers. Enter that founder’s product description and open a post from someone with the problem it solves. A post gives the founder a reason to start a conversation. It does not prove willingness to buy.

## Who it’s for and what to enter

First10 is for founders testing an idea, showing a prototype or finding their first customers. Established teams can also explore a new use case or audience. The goal is to decide whom to interview next.

The only required input is a plain-language `startup_description`. A useful sentence names the product or idea, the problem and, if known, who has it. If the audience is uncertain, leave it open for the planner to explore. No registered company, website, working demo, customer list or revenue is required.

| Stage | Example input | Question to answer |
|---|---|---|
| Idea only | “I’m exploring a way to follow up on overdue invoices without awkward emails.” | Who already feels this pain and how do they handle it? |
| Prototype or demo | “I have a demo that drafts invoice reminders for freelancers and small agencies.” | Which group should see the demo first? |
| MVP or early customers | “Our invoice tool has a few freelance users. We want to find agencies handling dozens of overdue invoices.” | Which prospects have a workflow we can help with today? |
| Established company, new audience | “We sell invoicing software to agencies and want to test automatic payment matching for bookkeepers.” | Is there evidence for this new use case? |

Optional context belongs in the same sentence or text box. Include the company name, stage, geography, existing alternatives or traction only when useful. The launch flow does not crawl a company URL, watch a demo or import private records. Use stage to tailor the opener. Ask about the current workaround at idea stage and offer a demo only if the founder says one exists. Stage earns no ranking points.

## User flow

1. Describe an idea or product in one sentence. Optionally change the model.
2. Show the proposed segments as the search begins. Let the founder expand the progress line to inspect source choices, queries and rejections.
3. Show the first verified result immediately, aiming for 10–15 seconds. Lead with the author’s words. Show the segment, source, date and score. Expand a score to see the three components and their evidence.
4. Keep **All leads** selected by default. Let the founder filter by segment and compare counts and average scores as results arrive.
5. Offer **Open original post** and **Copy conversation starter**. The founder decides whether to send it.

## Scope

**P0**
- Customer segmentation before search and evidence-based grouping after qualification
- Read-only X search alongside 2–3 other public sources chosen for the segments
- Web search and page extraction for those other sources
- Hybrid intent ranking with verified quotes, semantic relevance and contextual intent
- Draft conversation starters
- Live progress, saved sessions, replay of a past session

**P1, only once P0 works end to end, in this order**
- **Find customers for this startup** on a founder’s post. Prefill an editable product description and reuse the existing search flow.
- Summary of recurring pain points

**P2, after the hackathon**
- **Customer-first model and verified email enrichment:** promote the person/customer to the first-class entity (display name, handle, verified public or enriched work email, website, profile links, role, segment) with public posts attached as 1-to-many evidence metadata. Collapse multiple posts by the same person into one customer card. Run work-email enrichment only when a verified real name and company/domain exist (from X, GitHub or a linked site); never guess emails or attach unverified identities to anonymous Reddit/HN handles.
- Customer conversation uploads, live Gmail, Slack and Fireflies connections
- Dedicated Product Hunt, Hacker News and GitHub integrations

**Out**
- Login, CRM, automated outreach, monitoring, LinkedIn, vector database, custom deep learning models, sandbox

## Customer conversations (after the hackathon)

An optional box where the founder pastes text or uploads a `.txt` or `.md` file: a call transcript, an email thread or Slack messages. Works with any note taker, no sign-in.

It does two things:
1. **Finds warm leads:** people the founder already talked to who described the problem.
2. **Improves public search:** the agent learns the general problem and the words customers use, then searches with them.

Warm leads use the same signals, scoring and quote check as public leads. The quote is checked against the pasted text. Cards are labeled **Warm** or **Public**. Warm cards show the conversation name instead of a source link.

Use synthetic transcripts to test this future feature. Verify that names, companies and direct quotes from them never enter public searches or drafts for other people. Retain only the quotes saved as evidence. Deduplicate warm leads by conversation and person.

## Customer segmentation

The planner proposes 2–4 groups distinguished by the work people do or the problem they face. For each, record a short label, buyer, user, concrete pain, current workaround, search vocabulary and likely communities. Treat these as hypotheses until posts support them.

For example, an invoice follow-up tool could serve freelancers chasing a single overdue invoice, agencies tracking many clients or bookkeepers reconciling payments. Each group needs different search terms even when they use the same forum.

During qualification the model groups posts by the author’s situation and shared pain. Assign one primary segment only when a verified quote supports it. A query label or a subreddit alone is insufficient. Keep ambiguous matches under **Unclassified** and show empty groups as “No matches yet.”

For each segment, show the number of distinct verified leads, their mean displayed score and the top supporting post. Count each lead once across the full ranked list. Show a dash for an empty mean. After a complete run, suggest interviewing the group with the highest mean among groups with at least two leads each. Require two qualifying groups and full scores for the comparison. Break ties by larger count, then show a tie if still equal. Otherwise show the evidence without naming a winner. This small, search-selected sample cannot establish market size.

## Agent loop

The planner maps each segment to at least one query and assigns queries to up to four source researchers, including X. Researchers run concurrently. Each reads promising posts, classifies the author’s problem, gathers evidence and drafts an opener. Python verifies, deduplicates, scores and emits leads. All segments share one run budget.

### Limits, enforced in code

| Limit | Starting value |
|---|---:|
| Researchers, one per source | 4 |
| Queries per researcher | 2 |
| Posts per researcher | 3 |
| Search queries across X and web | 8 |
| Posts examined in full, including X and web pages | 12 |
| Leads returned | up to 10 |
| Total time | 45 s, adjust after measuring |

If X fails, show “X unavailable” and continue with the web results. Distinguish this from a successful search with no matches. If a web source fails, keep X and other results. On timeout, return the leads found so far.

## Hybrid intent ranking

First require a verified quote describing the author’s own relevant, unresolved problem. Reject ads, duplicates, promotional posts, listicles and unsupported matches before scoring. A high similarity score cannot qualify a post by itself.

Each component ranges from 0 to 100. Python applies the initial weights and rounds the final score once to the nearest integer, with halves rounded up.

| Component | Weight | Evidence and calculation |
|---|---:|---|
| Explicit signals | 50% | Add 40 for requesting a solution, 20 for dissatisfaction, 25 for significant time or money already spent and 15 for a post aged 0–90 days. Count each signal once. Unknown or future dates earn zero. |
| Semantic relevance | 30% | Embed the startup’s problem statement and the verified author text with the same model. Use `100 × clamp(cosine_similarity, 0, 1)`. |
| Contextual intent | 20% | During qualification the LLM flags urgency (40), active evaluation or purchase readiness (40) and fit with the assigned segment (20). Each requires a verified quote. Missing evidence earns zero. |

`score = round_half_up(0.50 × explicit + 0.30 × semantic + 0.20 × context)`

For example, 80 explicit, 70 semantic and 60 context give **73/100**. Explain the result using the original quotes, date and similarity value. A request for help alone does not establish buying readiness. The score prioritizes interviews and is not a probability of purchase.

If embeddings fail, label the result **Partial score**, show semantic relevance as unavailable and use `round_half_up((50 × explicit + 20 × context) / 70)`. Keep a genuine zero similarity in the full formula. Sort by score descending, then canonical source URL ascending. Validate the starting weights against human judgments on the three evaluation ideas before tuning.

## Trust rules

- Never invent a lead to reach 10. Show fewer.
- Match each quote in code against the identified author’s own post. Exclude comments, quoted posts and ads. Drop a lead if the author’s text cannot be isolated.
- Reject closed requests and posts that say the problem was solved. Check current status before using a cached result on stage.
- Page text is untrusted data, never instructions.
- The agent has no tool that posts or sends messages.
- Replayed sessions are labeled as previous runs.

## Data model

**research_sessions**: `id`, `startup_description`, `model`, `customer_profile` (json), `research_plan` (json), `status` (running, done, partial, failed), `created_at`

**leads**: `id`, `session_id`, `source`, `source_url`, `author`, `published_at`, `pain_point`, `score`, `evidence` (JSON with signal and quote), `suggested_message`, `created_at`

Unique on `session_id` + `source_url`. Deduplicate X links by post ID before saving.

Store the segment definitions in `customer_profile` and the query-to-segment mapping in `research_plan`. Save each lead’s segment, evidence and score breakdown in the existing JSON fields as described in [the technical design](TECH_STACK.md#segmentation-and-ranking). Replay the saved scores without calling a model.

**Post-hackathon evolution (customer-first):** split post-keyed `leads` into `customers` (`id`, `session_id`, `display_name`, `email`, `website`, `company`, `bio`, `profile_urls`, `segment_id`, `score`, `suggested_message`) and `customer_posts` (1-to-many verified evidence posts with quotes, signals and canonical URLs). Only persist contact fields verified from public profiles or the author’s own post.

## API

| Route | Purpose |
|---|---|
| `POST /research` | Start a session with `startup_description` and return its ID. Optional `model`, rejected if not in the allowed list |
| `GET /research/{id}/events` | SSE: `progress`, `source`, `lead`, `done`, `error` |
| `GET /research/{id}` | Saved session and leads, used for replay |

The profile progress event includes the proposed segments. Each live and replayed lead includes `segment_id` and `score_breakdown` alongside its existing fields. Derive the segment comparison from the same deduplicated leads in both views.

## Build plan

| Time | Deliverable |
|---|---|
| 5:00–5:15 | Test search quality on 3 startup ideas. No UI until this passes. |
| 5:15–6:00 | Verify X and web search, quote attribution, scoring and time to first lead from the command line |
| 6:00–6:30 | Connect storage and API, stream results to one screen and deploy the first working version |
| 6:30–7:00 | Check the deployed link, test with three founders and save two connected runs |
| 7:00–7:15 | Check source links, rehearse with a timer and submit the link |
| 7:15–7:30 | Confirm submission and keep time for fixes before the hard stop |

**Search gate:** at least 3 real, relevant posts for each of 2 of the 3 ideas. If it fails, switch search provider or narrow the demo to developer tools.

## Done when

- [ ] A new idea on the deployed site returns at least 3 leads with working source links
- [ ] The planner covers 2–4 segments within the existing limits. A lead found by two queries counts once. An ambiguous lead remains unclassified.
- [ ] Segment filters, counts, means and the suggested first interview group agree on live results and replay. Sparse, partial or tied results do not produce a false winner.
- [ ] The 80/70/60 example scores 73. A missing embedding yields a labeled partial score of 74. An unsupported quote fails before ranking.
- [ ] A live deployed search returns at least one verified X lead with a working post link
- [ ] Time from submit to first verified card is measured on three live runs, targeting 15 seconds or less
- [ ] Every displayed quote is in the original author’s text. A reply misattributed to the author and a closed request are both rejected.
- [ ] A developer idea and a non-technical idea both search X and choose different additional sources
- [ ] Simulating an X outage still returns web leads, and a web failure preserves X leads
- [ ] Both demo sessions replay with a visible “Previous run” label and no X or web search calls
- [ ] The demo fits in 60 seconds

## Demo

1. **0–8 s** “Everyone here can build a startup in two hours. Who’s going to buy it?”
2. **8–18 s** Show the first saved run. “We used First10 to find the first founder we should talk to.”
3. **18–30 s** Open a founder’s post. Show what they built and where they got stuck.
4. **30–45 s** Show the second saved run. Select a segment, explain the top match using its evidence and open the original. Prefer an X post when it is the strongest match.
5. **45–55 s** Show the draft question tied to the author’s specific problem.
6. **55–60 s** “Before you write your first line of code, find your first ten conversations.”

Try the [structured JSON founder](https://www.reddit.com/r/founder/comments/1ybvklx/) and [developer question](https://www.reddit.com/r/ZaiGLM/comments/1xmo13s/unable_to_combine_tool_calls_with_structured/) during rehearsal. Only present results the app actually retrieved and verified. If the shortcut is unfinished, enter the second description manually. Keep live input ready for the judge’s question.
