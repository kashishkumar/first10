import { useState } from "react";
import { ArrowUpRight, ChevronDown, History, LoaderCircle, Mail, MapPin, Radio } from "lucide-react";
import { lookupEmail } from "./session";
import { CopyButton, LeadCard } from "./lead";
import { groups, models, recommendation, type Group, type Prospect, type Run, type Segment } from "./research";

function status(run: Run, previous: boolean) {
  if (run.status === "failed") return "Search failed";
  if (run.status === "partial") return "Partial results";
  if (run.status === "done") return "Search complete";
  if (previous) return "Still running · Refresh for updates";
  if (run.leads.length) return "Checking more posts…";
  if (run.reading.length) return "Checking authors and quotes…";
  if (run.queries.length) return "Searching public posts…";
  return "Planning customer segments…";
}

function Plan({ run, previous }: { run: Run; previous: boolean }) {
  const count = run.sources.filter(s => s.chosen).length;
  return <details className="mt-4 text-sm">
    <summary className="flex flex-wrap items-center gap-2 py-2">
      {!previous && run.status === "running" && <LoaderCircle size={16} className="motion-safe:animate-spin"/>}
      <span role="status" className={run.status === "partial" ? "font-semibold text-amber-800" : "font-medium"}>
        {status(run, previous)}
      </span>
      <span className="text-muted-foreground">· {count} {count === 1 ? "source" : "sources"} · {run.queries.length} {run.queries.length === 1 ? "query" : "queries"}</span>
      <span className="inline-flex items-center gap-1 text-muted-foreground">Details <ChevronDown className="chevron" size={15}/></span>
    </summary>
    <div className="panel mt-2 grid gap-5 p-5 leading-relaxed md:grid-cols-2">
      <div><h3 className="eyebrow">Source choices</h3>
        {run.sources.map((source, index) => <p key={index} className="mt-2">
          <strong>{source.name}</strong> · {source.chosen ? "Chosen" : "Skipped"} · {source.reason}
        </p>)}
      </div>
      <div><h3 className="eyebrow">Queries</h3>
        {run.queries.map((query, index) => <p key={index} className="mt-2">
          <strong>{query.site ?? "Web"}</strong> · {run.profile?.segments.find(s => s.id === query.segment_id)?.label} {query.search}
        </p>)}
      </div>
      <div className="md:col-span-2"><h3 className="eyebrow">Rejections</h3>
        {previous ? "Rejections are only available during live searches." : <Rejections run={run}/>}
      </div>
    </div>
  </details>;
}

function Rejections({ run }: { run: Run }) {
  if (!run.rejected.length) return <p>No rejections reported.</p>;
  return <ul>{run.rejected.map((value, index) => <li key={index}>{value}</li>)}</ul>;
}

function SegmentDetails({ segment }: { segment: Segment }) {
  return <details className="text-[13px] leading-relaxed text-stone-600">
    <summary className="inline-flex items-center gap-1 py-1">Profile <ChevronDown className="chevron" size={13}/></summary>
    <dl className="mt-1 grid gap-1">
      {[
        ["Buyer", segment.buyer], ["User", segment.user], ["Pain", segment.pain],
        ["Workaround", segment.workaround], ["Search terms", segment.vocabulary.join(", ")],
        ["Communities", segment.communities.join(", ")],
      ].map(([key, value]) => <div key={key}><dt className="inline font-medium">{key} · </dt><dd className="inline">{value}</dd></div>)}
    </dl>
  </details>;
}

type Filter = string | null | undefined;
function average(row: Group) {
  return row.mean?.toLocaleString("en-US", { maximumFractionDigits: 2 }) ?? "—";
}

function GroupRow({ row, selected, choose }: {
  row: Group; selected: boolean; choose: (id: Filter) => void;
}) {
  const top = row.items[0];
  return <div className={"rounded-xl p-3 " + (selected ? "bg-orange-50 ring-1 ring-orange-200" : "hover:bg-muted")}>
    <button aria-pressed={selected} onClick={() => { choose(row.segment?.id ?? null); }}
      className="block w-full text-left text-sm">
      <span className="flex items-baseline justify-between gap-2 font-semibold">
        {row.segment?.label ?? "Unclassified"} <span className="tabular-nums">{row.items.length}</span>
      </span>
      <span className="mt-1 block text-[13px] text-muted-foreground">
        Mean score {average(row)}
        {!top && " · No matches yet"}
      </span>
    </button>
    <div className="mt-1 flex flex-wrap items-start justify-between gap-x-2">
      {top && <a className="source py-1 text-[13px]" href={top.source_url} target="_blank" rel="noopener noreferrer">
        Top post · {top.score} <ArrowUpRight size={14}/>
      </a>}
      {row.segment && <SegmentDetails segment={row.segment}/>}
    </div>
  </div>;
}

function Guidance({ run, rows }: { run: Run; rows: Group[] }) {
  const pick = recommendation(run, rows);
  if (pick === "tie") return <p>Tied on mean score and count. No clear first group.</p>;
  if (pick) return <p>Interview <strong>{pick.label}</strong> first. Ranked by mean score, then number of leads.</p>;
  return <p>A comparison needs a complete search, full scores and two groups with at least two leads each.</p>;
}

function Empty({ run, previous }: { run: Run; previous: boolean }) {
  if (run.status === "running") {
    if (previous) return <div className="panel p-6">Refresh to check for more results.</div>;
    const chosen = run.sources.filter(s => s.chosen);
    return <div className="panel grid gap-4 p-6">
      <div className="flex items-center gap-2 text-sm font-medium">
        <LoaderCircle size={16} className="motion-safe:animate-spin text-primary"/>
        <span>{status(run, false)}</span>
      </div>
      {chosen.length > 0 && <div className="flex flex-wrap gap-1.5 text-xs">
        {chosen.map(s => <span key={s.name} className="rounded-md bg-muted px-2 py-1 text-stone-700">{s.name}</span>)}
      </div>}
      {run.reading.length > 0 && <p className="text-xs text-muted-foreground">
        Checking {run.reading.length} public {run.reading.length === 1 ? "post" : "posts"} for verbatim quotes…
      </p>}
      <div aria-hidden className="grid gap-2.5 pt-1 motion-safe:animate-pulse">
        <div className="h-5 w-4/5 rounded-md bg-muted"/>
        <div className="h-5 w-3/5 rounded-md bg-muted"/>
        <div className="h-3.5 w-2/5 rounded-md bg-muted"/>
      </div>
    </div>;
  }
  if (run.status === "failed") return null;
  return <div className="panel p-6">
    <h2 className="font-serif text-xl">No matches yet</h2>
    <p className="mt-1 text-sm text-muted-foreground">
      {run.status === "partial" ? "The search ended early or a source was unavailable." : "No verified posts matched this selection."}
      {" "}Try another group or describe the problem in different words.
    </p>
  </div>;
}

const month = new Intl.DateTimeFormat("en-US", { month: "short", year: "numeric", timeZone: "UTC" });

function PersonFacts({ person }: { person: Prospect }) {
  const facts = [
    person.since && `In role since ${month.format(new Date(`${person.since}-01T00:00:00Z`))}`,
    person.followers && `${Number(person.followers).toLocaleString("en-US")} LinkedIn followers`,
  ].filter(Boolean);
  const place = person.location || (person.inferred_location && `${person.inferred_location} (inferred)`);
  return <>
    <p className="mt-2 flex items-start gap-1 text-[13px] leading-snug text-stone-700">
      <MapPin size={14} aria-hidden="true" className="mt-0.5 shrink-0"/>
      {place || "Location unavailable"}
    </p>
    {facts.length > 0 && <p className="mt-1 text-[12px] leading-snug text-muted-foreground">{facts.join(" · ")}</p>}
  </>;
}

function WhyProspect({ segment }: { segment: Segment | undefined }) {
  if (!segment) return null;
  return <p className="mt-2 text-[12px] leading-snug text-stone-700">
    <strong>Why this person?</strong> Their role may fit “{segment.buyer}”.
    <span className="mt-1 block"><strong>Ask about</strong> · {segment.pain}</span>
  </p>;
}

function LinkedInLink({ person }: { person: Prospect }) {
  const label = `Contact ${person.name} on LinkedIn`;
  return <a href={person.url} target="_blank" rel="noopener noreferrer"
    aria-label={label} title={label} className="inline-flex size-9 items-center justify-center rounded-lg border bg-white text-[#0a66c2] hover:bg-muted">
    <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true">
      <path d="M4.98 3.5a2.5 2.5 0 1 1 0 5 2.5 2.5 0 0 1 0-5ZM3 9.75h4V21H3V9.75Zm6.5 0h3.8v1.55h.05c.53-.95 1.83-1.95 3.77-1.95 4 0 4.75 2.5 4.75 5.8V21h-4v-5.2c0-1.25-.03-2.85-1.8-2.85-1.8 0-2.07 1.35-2.07 2.75V21h-4V9.75Z"/>
    </svg>
  </a>;
}

function EmailLink({ id, ownerKey, person }: { id: string; ownerKey: string; person: Prospect }) {
  const [state, setState] = useState<"idle" | "loading" | "missing" | "expired" | "error" | { email: string }>("idle");
  async function find() {
    setState("loading");
    try {
      const email = await lookupEmail(id, ownerKey, person.url);
      setState(email ? { email } : "missing");
    } catch (error) {
      setState(error instanceof Error && (error.cause === 404 || error.cause === 403) ? "expired" : "error");
    }
  }
  if (typeof state === "object") return <a href={"mailto:" + encodeURIComponent(state.email).replace("%40", "@")}
    className="inline-flex min-w-0 items-center gap-1.5 text-[13px] text-primary underline">
    <Mail size={16} className="shrink-0"/><span className="break-all">{state.email}</span>
  </a>;
  if (state === "missing" || state === "expired") return <span role="status" className="text-xs text-muted-foreground">
    {state === "expired" ? "Email lookup expired" : "No verified email found"}
  </span>;
  if (state === "error") return <button type="button" onClick={() => { void find(); }} className="text-xs underline">
    Retry email lookup
  </button>;
  const label = `Find verified work email for ${person.name}`;
  return <button type="button" aria-label={label} title={label} onClick={() => { void find(); }}
    disabled={state === "loading"} aria-busy={state === "loading"}
    className="inline-flex size-9 items-center justify-center rounded-lg border bg-white hover:bg-muted">
    {state === "loading" ? <LoaderCircle size={17} className="animate-spin"/> : <Mail size={17}/>}
  </button>;
}

function Prospects({ people, run }: { people: Prospect[]; run: Run }) {
  if (!people.length) return null;
  return <section aria-labelledby="prospects" className="grid gap-3">
    <div>
      <h2 id="prospects" className="font-serif text-xl">People to contact</h2>
      <p className="mt-1 text-[13px] leading-relaxed text-muted-foreground">
        Selected by job title. These profiles don’t count toward your scored leads.
      </p>
    </div>
    <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      {people.map(person => <li key={person.url} className="panel flex flex-col items-start gap-3 p-4">
        <div className="min-w-0 flex-1">
          <h3 className="leading-tight font-semibold">{person.name}</h3>
          <p className="mt-1 text-[13px] leading-snug text-stone-600">{person.headline}</p>
          <PersonFacts person={person}/>
          <WhyProspect segment={run.profile?.segments.find(s => s.id === person.segment_id)}/>
        </div>
        <div className="flex w-full items-center gap-2">
          <LinkedInLink person={person}/>
          {run.id && run.ownerKey && person.can_lookup_email &&
            <EmailLink key={run.id} id={run.id} ownerKey={run.ownerKey} person={person}/>}
        </div>
      </li>)}
    </ul>
  </section>;
}

function Leads({ run, previous }: { run: Run; previous: boolean }) {
  const [filter, choose] = useState<Filter>();
  const rows = groups(run);
  const group = rows.find(row => (row.segment?.id ?? null) === filter);
  const visible = group?.items ?? run.leads;
  const labels = new Map(run.profile?.segments.map(s => [s.id, s.label]));
  return <div className="mt-5 grid items-start gap-5 md:grid-cols-[270px_minmax(0,1fr)] lg:gap-7">
    <aside className="panel grid min-w-0 gap-1 p-3">
      <h2 className="eyebrow px-3 pt-2 pb-1">Proposed segments</h2>
      <div className="segment-list">
      <button aria-pressed={!group} onClick={() => { choose(undefined); }}
        className="flex justify-between rounded-xl p-3 text-sm font-semibold hover:bg-muted aria-pressed:bg-foreground aria-pressed:text-white">
        All leads <span>{run.leads.length}</span>
      </button>
      {rows.map(row => <GroupRow key={row.segment?.id ?? ""} row={row} selected={row === group} choose={choose}/>)}
      </div>
      <div className="m-2 mt-3 grid gap-2 border-t pt-3 text-xs leading-relaxed text-muted-foreground">
        <Guidance run={run} rows={rows}/>
        <p className="hidden md:block">These posts can guide interviews. They can’t establish market size or predict a purchase.</p>
      </div>
    </aside>
    <section aria-label="Ranked leads" className="grid min-w-0 gap-4">
      <Prospects run={run} people={run.prospects.filter(person => !group || person.segment_id === filter)}/>
      {visible.length > 0 && <h2 className="mt-2 font-serif text-xl">People who posted about this problem</h2>}
      {!visible.length && <Empty run={run} previous={previous}/>}
      {visible.map(item => <LeadCard key={item.source_url} item={item}
        label={labels.get(item.segment_id ?? "") ?? "Unclassified"}/>)}
    </section>
  </div>;
}

function Notices({ run }: { run: Run }) {
  return <>
    {run.incomplete && <p role="alert">Some posts could not be displayed. The comparison is incomplete.</p>}
    {run.messages.map(message => <p key={message} className="mt-2 text-sm font-medium text-amber-800">{message}</p>)}
    {run.status === "failed" && <p role="alert">{run.error ?? "This search failed. Start a new search to try again."}</p>}
  </>;
}

export function Results({ run, idea, kind, model }: { run: Run; idea: string; kind: "live" | "replay"; model: string }) {
  const previous = kind === "replay";
  return <main className="mx-auto max-w-[1160px] px-4 pt-4 pb-16 [overflow-wrap:anywhere] sm:px-9">
    <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
      <span className="inline-flex items-center gap-1.5 rounded-md bg-orange-100 px-2 py-1 font-semibold text-orange-900">
        {previous ? <History size={14}/> : <Radio size={14}/>}
        {previous ? "Previous run" : "Live search"}
      </span>
      {models.get(model) ?? model}
      {run.id && <div className="sm:ml-auto"><CopyButton label="Copy run link" value={location.href}/></div>}
    </div>
    <h1 className="mt-3 font-serif text-3xl tracking-tight sm:text-[40px] sm:leading-tight">{idea}</h1>
    <p className="mt-2 hidden max-w-3xl text-sm text-muted-foreground empty:hidden md:block">{run.profile?.problem_statement}</p>
    <Plan run={run} previous={previous}/>
    <Notices run={run}/>
    <Leads run={run} previous={previous}/>
  </main>;
}
