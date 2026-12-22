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
