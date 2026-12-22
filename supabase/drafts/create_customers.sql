-- Draft for IND-169. `supabase db push` only reads migrations/, so this stays inactive
-- until it is moved there with a timestamp. Adds tables and copies leads. Drops nothing.

create table customers (
  id uuid primary key default gen_random_uuid(),
  session_id uuid not null references research_sessions (id) on delete cascade,
  source text not null,
  handle text,
  display_name text,
  email text,
  email_status text check (email_status in ('public', 'verified')),
  email_source text check (email_source in ('post', 'x_profile', 'github_profile', 'hunter', 'apollo', 'treg')),
  website text,
  company text,
  role text,
  bio text,
  profile_urls text[] not null default '{}',
  segment_id text,
  score int not null check (score between 0 and 100),
  suggested_message text not null,
  created_at timestamptz not null default now(),
  -- An email without a traceable source is never stored.
  check (num_nulls(email, email_status, email_source) in (0, 3)),
  unique (id, session_id)
);

-- One customer per account. Unknown authors have no handle and are never merged.
create unique index customers_account on customers (session_id, source, lower(handle));

create table customer_posts (
  id uuid primary key default gen_random_uuid(),
  customer_id uuid not null,
  session_id uuid not null,
  source_url text not null,
  published_at date,
  pain_point text not null,
  segment_id text,
  score int not null check (score between 0 and 100),
  evidence jsonb not null check (jsonb_typeof(evidence) = 'array'),
  score_breakdown jsonb,
  created_at timestamptz not null default now(),
  unique (session_id, source_url),
  foreign key (customer_id, session_id) references customers (id, session_id) on delete cascade
);

create index customer_posts_customer on customer_posts (customer_id);

-- No policies: only the backend's service role can read or write.
alter table customers enable row level security;
alter table customer_posts enable row level security;

-- Only the backend's secret key gets table access; the public key gets none.
revoke all on customers, customer_posts from anon, authenticated;
grant select, insert, update, delete on customers, customer_posts to service_role;

-- Copy saved leads. Evidence is a plain list in the oldest rows and an object since IND-166.
-- Each customer takes the ID of its best lead, so posts need no matching by name.
create temporary table unpacked on commit drop as
select
  *,
  first_value(id) over (
    partition by session_id, source, coalesce(lower(author), source_url)
    order by score desc, source_url collate "C"
  ) as customer_id
from (
  select *, case when jsonb_typeof(evidence) = 'object' then evidence else jsonb_build_object('evidence', evidence) end as packed
  from leads
) saved;

insert into customers (
  id, session_id, source, handle, display_name, email, email_status, email_source,
  website, company, role, bio, profile_urls, segment_id, score, suggested_message
)
select
  top.id, top.session_id, top.source, top.author,
  c.display_name, c.mail ->> 'email', c.mail ->> 'email_status', c.mail ->> 'email_source',
  c.website, c.company, c.role, c.bio,
  array_remove(array[c.profile_url] || array(
    select distinct link
    from unpacked u, jsonb_array_elements_text(u.packed -> 'contact' -> 'links') link
    where u.customer_id = top.id
    order by link
  ), null),
  top.packed ->> 'segment_id', top.score, top.suggested_message
from unpacked top
cross join lateral (
  -- Same rule as the UI: the strongest post wins each field, and an email keeps its own source.
  select
    (array_agg(contact ->> 'display_name') filter (where contact ->> 'display_name' is not null))[1] as display_name,
    (array_agg(contact ->> 'website') filter (where contact ->> 'website' is not null))[1] as website,
    (array_agg(contact ->> 'company') filter (where contact ->> 'company' is not null))[1] as company,
    (array_agg(contact ->> 'role') filter (where contact ->> 'role' is not null))[1] as role,
    (array_agg(contact ->> 'bio') filter (where contact ->> 'bio' is not null))[1] as bio,
    (array_agg(contact ->> 'profile_url') filter (where contact ->> 'profile_url' is not null))[1] as profile_url,
    (array_agg(contact) filter (where contact ->> 'email' is not null))[1] as mail
  from (
    select packed -> 'contact' as contact
    from unpacked u
    where u.customer_id = top.id
    order by score desc, source_url collate "C"
  ) ranked
) c
where top.id = top.customer_id;

insert into customer_posts (
  customer_id, session_id, source_url, published_at, pain_point, segment_id, score, evidence, score_breakdown, created_at
)
select
  customer_id, session_id, source_url, published_at, pain_point, packed ->> 'segment_id', score,
  packed -> 'evidence', nullif(packed -> 'score_breakdown', 'null'), created_at
from unpacked;
