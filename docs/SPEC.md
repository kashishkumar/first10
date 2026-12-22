# First10: spec

**Who’s already asking for what you’re building?**

Hackathon: The Founder Wishlist, Dec 21 2026, 90 Gold St, SF. Build 5:00–7:30 PM, submit the link by 7:30, 60-second demo. Scored on [criteria.md](../criteria.md). Everything is built on the night.

Stack and setup: [TECH_STACK.md](TECH_STACK.md)

## Problem

Founders can build a product quickly but struggle to find people who need it. Those people are often already describing the problem in public.

## Product

The founder describes their startup in a sentence. An agent works out who has the problem, decides where those people talk, searches there, and returns up to 10 real posts ranked by intent. Each has a quote, a source link and a draft opening message.

**Demo goal** — Use First10 to find a founder struggling to get customers. Enter that founder’s product description and open a post from someone with the problem it solves. A post gives the founder a reason to start a conversation. It does not prove willingness to buy.

## User flow

1. Enter a startup description. Optionally change the model.
2. Show one line of progress. Let the founder expand it to inspect source choices, queries and rejections.
3. Show the first verified result immediately, aiming for 10–15 seconds. Keep searching and ranking in the background. Lead with the author’s words, then explain the match and show the source, date and evidence behind the score.
4. Offer **Open original post** and **Copy conversation starter**. The founder decides whether to send it.

## Scope

**P0**
- Customer profile: buyer, user, pains, current alternatives, words they use
- Read-only X search in the first round, alongside 2–4 other public sources selected for the customer
- Web search and page extraction for those other sources
- Lead qualification with quoted evidence, scored in code
- Draft conversation starters
- Live progress, saved sessions, replay of a past session

**P1, only once P0 works end to end, in this order**
- **Find customers for this startup** on a founder’s post. Prefill an editable product description and reuse the existing search flow.
- Summary of recurring pain points

**P2, after the hackathon**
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

## Agent loop

A planner profiles the customer and chooses up to four sources, including X. It starts one researcher per source, all at once. Each researcher searches, reads the best posts, drafts an opener and emits each verified lead.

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

## Scoring

The model marks each signal true or false with a supporting quote. Code adds the points.

| Signal | Points |
|---|---:|
| Asks for a solution | 25 |
| Problem matches the product | 25 |
| Unhappy with current solution | 15 |
| Already spends money or significant time | 15 |
| Fits the customer profile | 10 |
| Posted within the last 90 days | 10 |

Recency comes from the post date. Unknown and future dates earn no recency points.

Exclude ads, competitor marketing, listicles, duplicates and posts with no clear customer problem. The score measures expressed intent, not the chance of a sale.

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

## API

| Route | Purpose |
|---|---|
| `POST /research` | Start a session with `startup_description` and return its ID. Optional `model`, rejected if not in the allowed list |
| `GET /research/{id}/events` | SSE: `progress`, `source`, `lead`, `done`, `error` |
| `GET /research/{id}` | Saved session and leads, used for replay |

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
4. **30–45 s** Show the second saved run for that product. Read one matching request and open the original. Prefer an X post when it is the strongest match.
5. **45–55 s** Show the draft question tied to the author’s specific problem.
6. **55–60 s** “Before you write your first line of code, find your first ten conversations.”

Try the [structured JSON founder](https://www.reddit.com/r/founder/comments/1ybvklx/) and [developer question](https://www.reddit.com/r/ZaiGLM/comments/1xmo13s/unable_to_combine_tool_calls_with_structured/) during rehearsal. Only present results the app actually retrieved and verified. If the shortcut is unfinished, enter the second description manually. Keep live input ready for the judge’s question.
