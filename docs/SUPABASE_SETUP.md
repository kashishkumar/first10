# First10: Supabase setup

Project `first10`, ref `unbiadffkdcbhfbbqkwj`, US East. Run the Railway backend in US East too.

## Status (Dec 21, 6:23 PM)

- [x] Project created
- [x] URL, publishable key and secret key saved in `.env` (git-ignored); secret key tested
- [x] Table SQL tested on a throwaway local Postgres
- [x] Tables created on `first10`
- [x] Backend writes, reads and deletes a test session (including segmented JSONB replay; public key denied on both tables)
- [ ] Supabase CLI logged in to the account that owns `first10`, project linked
- [ ] Migration marked as applied

## Create the tables

Open the [SQL Editor](https://supabase.com/dashboard/project/unbiadffkdcbhfbbqkwj/sql/new), paste this and click **Run**. It only adds two empty tables. The source file is [the migration](../supabase/migrations/20261222013053_create_research_tables.sql).

```sql
create table research_sessions (
  id uuid primary key default gen_random_uuid(),
  startup_description text not null,
  model text not null,
  customer_profile jsonb,
  research_plan jsonb,
  status text not null default 'running' check (status in ('running', 'done', 'partial', 'failed')),
  created_at timestamptz not null default now()
);

create table leads (
  id uuid primary key default gen_random_uuid(),
  session_id uuid not null references research_sessions (id) on delete cascade,
  source text not null,
  source_url text not null,
  author text,
  published_at date,
  pain_point text not null,
  score int not null check (score between 0 and 100),
  evidence jsonb not null,
  suggested_message text not null,
  created_at timestamptz not null default now(),
  unique (session_id, source_url)
);

-- No policies: only the backend's service role can read or write.
alter table research_sessions enable row level security;
alter table leads enable row level security;

-- Only the backend's secret key gets table access; the public key gets none.
revoke all on research_sessions, leads from anon, authenticated;
grant select, insert, update, delete on research_sessions, leads to service_role;
```

## Access

- Only the backend's secret key (`SUPABASE_SERVICE_ROLE_KEY`) can read or write these tables. The public key gets nothing.
- Get or rotate keys on the [API keys page](https://supabase.com/dashboard/project/unbiadffkdcbhfbbqkwj/settings/api-keys).

## After submitting

Running the SQL by hand means Supabase doesn't record the migration. Once the CLI is logged in:

```bash
supabase link --project-ref unbiadffkdcbhfbbqkwj
supabase migration repair --status applied 20261222013053
```
