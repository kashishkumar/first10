import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, Check, ChevronDown, Copy, MessageSquareText } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { Contact, Customer, Lead } from "./research";

const signalNames = new Map([
  ["problem_matches", "Problem match"], ["asks_for_solution", "Seeking a solution"],
  ["unhappy_with_current", "Dissatisfied"], ["spends_money_or_time", "Time or money spent"],
  ["urgency", "Urgency"], ["purchase_readiness", "Evaluating options"],
  ["segment_fit", "Segment fit"], ["fits_profile", "Profile fit"],
]);

function date(value: string | null) {
  if (!value || Number.isNaN(Date.parse(value))) return "Date unknown";
  return new Date(value).toLocaleDateString("en-US", { dateStyle: "medium", timeZone: "UTC" });
}

export function CopyButton({ value, label }: { value: string; label: string }) {
  const [notice, setNotice] = useState("");
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => { clearTimeout(timer.current); }, []);
  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setNotice("Copied");
    } catch {
      setNotice("Select and copy manually");
    }
    clearTimeout(timer.current);
    timer.current = setTimeout(() => { setNotice(""); }, 3000);
  }
  return <Button variant="outline" className="bg-white" onClick={() => { void copy(); }}>
    {notice === "Copied" ? <Check/> : <Copy/>}<span aria-live="polite">{notice || label}</span>
  </Button>;
}

const parts = [
  ["explicit", "Explicit signals"], ["semantic", "Semantic relevance"], ["context", "Contextual intent"],
] as const;

function Components({ item }: { item: Lead }) {
  const scores = item.score_breakdown;
  if (!scores) return <p>Component scores weren’t saved for this run.</p>;
  return <>
    <div className="grid gap-2 sm:grid-cols-3">
      {parts.map(([key, name]) => <div className="rounded-xl bg-muted p-3" key={key}>
        <p className="text-xs">{name}</p>
        <span className="text-lg font-semibold">{scores[key]?.toLocaleString("en-US", {maximumFractionDigits: 2}) ?? "Unavailable"}</span>
        <span className="ml-1 text-xs text-muted-foreground">× {(scores.weights[key] * 100).toLocaleString("en-US", {maximumFractionDigits: 2})}%</span>
      </div>)}
    </div>
    <p className="mt-2 text-xs leading-relaxed text-muted-foreground">
      {scores.mode === "partial" ? "Similarity unavailable. Only explicit signals and context count."
        : "Similarity compares the author’s text with the problem using " + (scores.embedding_model ?? "an embedding model") + "."}
      {" "}Post date · {date(item.published_at)}. Recent posts can earn 15 explicit points.
    </p>
  </>;
}

function Score({ item }: { item: Lead }) {
  return <details className="rule text-sm">
    <summary className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <span className="inline-flex items-center rounded-md bg-stone-100 px-2 py-1 font-semibold">
        {item.score}<span className="text-xs font-normal text-muted-foreground">/100</span>
      </span>
      <span className="font-medium">{item.score_breakdown?.mode === "partial" ? "Partial score" : "Intent score"}</span>
      <span className="ml-auto inline-flex items-center gap-1 text-muted-foreground">Evidence <ChevronDown className="chevron" size={14}/></span>
    </summary>
    <div className="mt-4">
      <Components item={item}/>
      {item.evidence.map(({signal, quote}, index) => <div key={index} className="mt-3">
        <h4 className="font-medium">{signalNames.get(signal) ?? signal.replaceAll("_", " ")}</h4>
        <blockquote className="mt-1 border-l-2 pl-3 leading-relaxed text-stone-600">“{quote}”</blockquote>
      </div>)}
    </div>
  </details>;
}

function Starter({ value }: { value: string }) {
  return <div className="rule flex flex-wrap items-center justify-between gap-2 text-sm">
    <details className="group contents">
      <summary className="flex items-center gap-1.5 py-2 font-medium">
        <MessageSquareText size={16}/> Draft question <ChevronDown className="chevron" size={14}/>
      </summary>
      <p className="order-last w-full rounded-xl bg-muted p-4 leading-relaxed select-text">{value}</p>
    </details>
    <CopyButton value={value} label="Copy conversation starter"/>
  </div>;
}

const profiles = new Map([
  ["reddit.com", ["Reddit", "https://www.reddit.com/user/"]], ["x.com", ["X", "https://x.com/"]],
  ["github.com", ["GitHub", "https://github.com/"]], ["news.ycombinator.com", ["Hacker News", "https://news.ycombinator.com/user?id="]],
]);

export function ContactLink({ href, site }: { href: string; site: string }) {
  return <a href={href} target="_blank" rel="noopener noreferrer"
    className="inline-flex shrink-0 items-center gap-1 rounded-lg border bg-white px-2.5 py-1.5 text-[13px] font-medium hover:bg-muted">
    Contact on {site} <ArrowUpRight size={14}/>
  </a>;
}

const emailSources = new Map([
  ["post", "Shared in their post"], ["x_profile", "Public on X"], ["github_profile", "Public on GitHub"],
  ["hunter", "Verified by Hunter"], ["apollo", "Verified by Apollo"], ["treg", "Verified by treg"],
]);

function host(link: string) {
  return new URL(link).hostname.replace(/^www\./, "");
}

function ContactDetails({ contact }: { contact: Contact }) {
  const job = [contact.role, contact.company].filter(Boolean).join(" · ");
  const links = [contact.website, ...contact.links].filter(link => link != null);
  return <>
    {job && <p className="text-sm text-stone-600">{job}</p>}
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-[13px]">
    {contact.email && <span className="inline-flex flex-wrap items-center gap-2">
      <a className="source" href={"mailto:" + contact.email}>{contact.email}</a>
      <span className="text-muted-foreground">{emailSources.get(contact.email_source ?? "") ?? "Source unknown"}</span>
      <CopyButton value={contact.email} label="Copy email"/>
    </span>}
    {!contact.email && contact.reach_via === "email" && <span className="text-muted-foreground">Email hidden on saved runs</span>}
    {[...new Set(links)].map(link => <a key={link} className="source" href={link} target="_blank" rel="noopener noreferrer">
      {host(link)} <ArrowUpRight size={14}/>
    </a>)}
    </div>
  </>;
}

function ProfileLink({ item }: { item: Lead }) {
  const [site, base] = profiles.get(item.source) ?? [];
  if (!item.author || !site) return null;
  return <ContactLink site={site} href={(base ?? "") + encodeURIComponent(item.author)}/>;
}

function Person({ customer: { contact, top }, label }: { customer: Customer; label: string }) {
  const handle = top.author || "Unknown author";
  const name = contact?.display_name ?? handle;
  return <div className="grid gap-2">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div className="min-w-0">
        <h3 className="text-lg leading-tight font-semibold">{name}</h3>
        {name !== handle && <p className="text-[13px] text-muted-foreground">@{handle}</p>}
        <p className="mt-0.5 text-[13px] font-medium text-primary">{label}</p>
      </div>
      <ProfileLink item={top}/>
    </div>
    {contact && <ContactDetails contact={contact}/>}
  </div>;
}

function MorePosts({ posts }: { posts: Lead[] }) {
  return <details className="rule text-sm">
    <summary className="flex items-center gap-1.5 py-2 font-medium">
      {posts.length} more {posts.length === 1 ? "post" : "posts"} <ChevronDown className="chevron" size={14}/>
    </summary>
    <ul className="mt-2 grid gap-3">
      {posts.map(post => <li key={post.source_url}>
        <blockquote className="border-l-2 pl-3 leading-relaxed text-stone-600">“{primary(post)?.quote}”</blockquote>
        <a className="source text-[13px]" href={post.source_url} target="_blank" rel="noopener noreferrer">
          {date(post.published_at)} · {post.score}/100 <ArrowUpRight size={14}/>
        </a>
      </li>)}
    </ul>
  </details>;
}

function primary(item: Lead) {
  return item.evidence.find(e => e.signal === "problem_matches") ?? item.evidence[0];
}

export function CustomerCard({ customer, label }: { customer: Customer; label: string }) {
  const { top, more } = customer;
  return <article className="panel grid gap-4 p-5 sm:p-6">
    <Person customer={customer} label={label}/>
    <blockquote className="font-serif text-[22px] leading-[1.32] tracking-[-.025em] sm:text-[26px]">
      “{primary(top)?.quote}”
    </blockquote>
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-muted-foreground">
      {top.source}<span>·</span>{date(top.published_at)}
      <a className="source sm:ml-auto" href={top.source_url} target="_blank" rel="noopener noreferrer">
        Open original post <ArrowUpRight size={15}/>
      </a>
    </div>
    <p className="text-sm leading-relaxed text-stone-600">{top.pain_point}</p>
    <div className="flex flex-wrap gap-1.5 text-xs">
      {Array.from(new Set(top.evidence.map(e => e.signal)), signal =>
        <span key={signal} className="rounded-md bg-muted px-2 py-1 text-stone-600">
          {signalNames.get(signal) ?? signal.replaceAll("_", " ")}
        </span>)}
    </div>
    <Score item={top}/>
    {more.length > 0 && <MorePosts posts={more}/>}
    {top.suggested_message && <Starter value={top.suggested_message}/>}
  </article>;
}
