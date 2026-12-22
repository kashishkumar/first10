# First10: what's left

Checked Dec 21, 6:23 PM PT. Submit by 7:30 PM. Scope and acceptance checks are in [SPEC.md](SPEC.md).

**Live and working (on `feat/ind-*` branches, deployed):**
- **Supabase (`first10`, US East):** tables created, RLS enabled, anon/authenticated revoked, backend CRUD + segmented JSONB replay verified.
- **Agent & scoring (IND-165):** 2–4 segments, 50/30/20 hybrid ranking (`openai/text-embedding-3-small` via OpenRouter) + partial fallback, strict author isolation, real parallel Deep Agents subagent delegation. Search gate passed on all 3 eval ideas (5, 7, 7 leads; 19.4–20.9 s to first lead).
- **API on Railway (IND-167):** `POST /research`, buffered named SSE `/events`, `GET /research/{id}` replay, CORS for `https://first10-ten.vercel.app`. Latest corrected Deep Agents release live; 98 combined tests pass.
- **Frontend on Vercel (IND-168):** live at `https://first10-ten.vercel.app` (12 tests passing).

## 1. X search, in progress (IND-164)

Read-only `TWITTER_RECENT_SEARCH` adapter is written and outage isolation is verified in tests.

- [ ] Finish creating the separate read-only **First10 Reader** X app on existing $2.02 credits and verify a live query
- [ ] Add verified X credentials to Railway and confirm at least one live X lead with a working link (also flips runs from `partial` to `done`, enabling the segment winner recommendation)

## 2. Budget & final production smoke (IND-167 / IND-168)

- [x] **You:** raise the OpenRouter key limit at [openrouter.ai/settings/keys](https://openrouter.ai/settings/keys)
- [x] Run the single shared Vercel smoke against the corrected Railway deploy and verify SSE + saved replay match (`?run=4e42def8-2509-4ef2-96e6-8df23ea6fa90`, 18.35 s to first paint)
- [ ] Save two connected demo runs (founder run + their product's customer run) and update the hardcoded `Previous run` link in `frontend/app/page.tsx` and [DEMO.md](DEMO.md)

## 3. Before submitting, by 7:15 PM

- [ ] Verify every "Done when" check in [SPEC.md](SPEC.md) on `https://first10-ten.vercel.app` (note: live first-lead latency with real Deep Agents delegation is ~19–21 s vs. 15 s target)
- [ ] Recheck original post links and confirm requests are still open
- [ ] Rehearse the 60-second demo with a timer and submit the production link

## After submitting

- [ ] Merge `feat/ind-164` through `feat/ind-168` into `main` and update [AGENTS.md](../AGENTS.md) with backend + frontend commands
- [ ] Log the Supabase CLI in, link `unbiadffkdcbhfbbqkwj` and mark migration `20261222013053` as applied
- [ ] Delete `SUPABASE_DB_PASSWORD` from `.env` (not the password for `first10`)
- [ ] Remove duplicate [backend/schema.sql](../backend/schema.sql) so the migration is the single schema source
