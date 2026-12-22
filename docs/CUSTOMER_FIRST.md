# Customer-first model (IND-169)

Each person is a customer. Their public posts are the evidence. Requirements: [SPEC.md](SPEC.md). The code is in [people.py](../backend/people.py). Nothing calls it until the integration patch is applied.

## What counts as a verified fact

| Fact | Accepted from | Rejected |
|---|---|---|
| Email, `public` | The author's GitHub email, a bio where one address stands alone, or a post that says "email me at…" | Any other address in a post, usually a vendor's. Posts with a quotation mark or "they said" before the address. Bios that mention an agent, press or support. No-reply and obfuscated addresses |
| Email, `verified` | Hunter, when the mailbox is `valid` and the name, employer and email domain all match | `accept_all`, `unknown`, any mismatch |
| Website | Profile link, or "my site is…" in a post | Any other link in a post |
| Name | GitHub or X profile of the account that posted | Names mentioned in Reddit, Hacker News or forum posts |
| Role, LinkedIn link | Exa, when name and current employer match exactly one person. A company the author published must match | Two matches, past jobs, similar names |

An Exa search needs a full name plus a company or website from the author's profile. An email lookup also needs a company, either published on their GitHub profile or confirmed by Exa. X profiles have no company field, so X authors get no email lookup without Exa. Reddit, Hacker News and AgingCare handles have no published name, so they are never looked up. Every lookup is optional and has a timeout. A failure leaves the field empty and never marks the run partial.

## Lead payload

`contact` is a new key beside `evidence`, `segment_id` and `score_breakdown`, live and on replay. It is stored inside `leads.evidence`, so no migration is needed and older sessions still load.

```json
{
  "handle": "jdoe", "profile_url": "https://github.com/jdoe", "display_name": "Jane Doe",
  "email": "jane@acme.com", "email_status": "verified", "email_source": "hunter",
  "website": "https://acme.com", "company": "Acme", "role": "Head of Ops", "bio": null,
  "links": ["https://www.linkedin.com/in/jdoe"], "reach_via": "email"
}
```

`email_status` is `public` or `verified`. `email_source` is `post`, `x_profile`, `github_profile`, `hunter`, `apollo` or `treg`. All three email fields are set or none are. `reach_via` is `email`, `profile`, `website` or `post`.

## Card

1. Name, handle and segment, then role and company.
2. Email with its source and a copy button, then profile links. No email shows no placeholder, unless one is hidden on a saved run.
3. The strongest post: quote, date, link, score and draft question.
4. "N more posts" for the same account. Contact details found in any of them are merged, with the strongest post winning each field.

Segment counts and means use customers, scored by their best post. Accounts are never merged on a shared name.

## Integrate after IND-164 to 168 merge

1. From the repo root: `git apply --3way docs/ind-169-integration.patch`. It edits `x_search.py`, `agent.py`, `storage.py`, `api.py`, `lead.tsx`, `research.ts`, `results.tsx` and their tests. It does not touch the model lists.
2. Run the checks in `backend/` and `frontend/`, then delete the patch.
3. Add the keys you want to Railway. `GITHUB_TOKEN`: GitHub hides public emails from anonymous requests and allows them only 60 an hour. A token with no scopes is enough. `EXA_API_KEY`: people search. `HUNTER_API_KEY`: verified work emails.
4. Run one live search per key before relying on it. Exa and Hunter are tested against mocked responses only.

## Emails on shared links

Run links have no login, so emails are removed from every response a link can fetch. `GET /research/{id}` always hides them. `GET /research/{id}/events` shows them only to its first subscriber, the browser that started the search. Any later or reconnecting subscriber gets the hidden version.

`people.hide_emails` clears `email`, `email_status` and `email_source`, and replaces any address inside a bio, quote or draft with `[email hidden]`. Name, handle, links, company and `reach_via` stay. The card then says "Email hidden on saved runs". The database keeps the original.

**Side effect:** the founder also loses the emails after a reload, because a reload is a replay. Copy them during the live run. Showing them later needs a login.

## Later

- **Tables:** move [create_customers.sql](../supabase/drafts/create_customers.sql) into `supabase/migrations/` with a timestamp. It adds `customers` and `customer_posts`, copies saved leads and drops nothing. `people.group_customers` builds the same grouping for new writes.
- **Apollo or treg:** pass any async function from `Identity` to `WorkEmail | None` as `find_email`. Return an email only if the provider verified the mailbox and its name and employer match.
- **Finding people by segment:** `people.search_people("ops leads at small agencies")`. These are prospects. They become leads only with a verified post.
- **Merging one person across platforms:** needs proof from both accounts. Not built.
