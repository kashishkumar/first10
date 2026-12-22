import { z } from "zod";

export const models = new Map([
  ["anthropic/claude-sonnet-5.6", "Claude Sonnet 5.6"],
  ["anthropic/claude-opus-5.6", "Claude Opus 5.6"],
  ["anthropic/claude-opus-5.5", "Claude Opus 5.5"],
  ["anthropic/claude-haiku-5.5", "Claude Haiku 5.5"],
  ["openai/gpt-6.3-astra", "GPT-6.3 Astra"],
  ["openai/gpt-6.1-terra", "GPT-6.1 Terra"],
  ["google/gemini-4-neon", "Gemini 4 Neon"],
  ["google/gemini-helium", "Gemini Helium"],
]);
export const defaultModel = "anthropic/claude-opus-5.6";
const segment = z.object({
  id: z.string(), label: z.string(), buyer: z.string(), user: z.string(),
  pain: z.string(), workaround: z.string(),
  vocabulary: z.array(z.string()), communities: z.array(z.string()),
});
const profile = z.object({
  problem_statement: z.string().optional(),
  segments: z.array(segment).default([]),
});
const source = z.object({ name: z.string(), chosen: z.boolean(), reason: z.string() });
const query = z.object({
  search: z.string(), site: z.string().nullish(), segment_id: z.string().nullish(),
});
const weights = z.object({ explicit: z.number(), semantic: z.number(), context: z.number() });
const components = z.object({
  explicit: z.number(), context: z.number(), weights, embedding_model: z.string().nullish(),
});
const breakdown = z.discriminatedUnion("mode", [
  components.extend({ mode: z.literal("full"), semantic: z.number() }),
  components.extend({ mode: z.literal("partial"), semantic: z.null() }),
]);
const contact = z.object({
  handle: z.string().nullish(), display_name: z.string().nullish(),
  role: z.string().nullish(), company: z.string().nullish(), bio: z.string().nullish(),
  // One bad link must not hide who the person is.
  profile_url: z.url({ protocol: /^https$/ }).nullish().catch(null),
  website: z.url({ protocol: /^https?$/ }).nullish().catch(null),
  links: z.array(z.url({ protocol: /^https?$/ })).default([]).catch([]),
  email: z.email().nullish(), email_status: z.enum(["public", "verified"]).nullish(),
  email_source: z.string().nullish(), reach_via: z.string().nullish(),
});
const lead = z.object({
  source: z.string(), source_url: z.url({ protocol: /^https$/ }),
  author: z.string().nullable(), published_at: z.string().nullable(),
  pain_point: z.string(), score: z.int(), suggested_message: z.string(),
  evidence: z.array(z.object({ signal: z.string(), quote: z.string().trim().min(1) })).min(1),
  segment_id: z.string().nullish(), score_breakdown: breakdown.nullish(),
  // A bad contact must not hide a verified post.
  contact: contact.nullish().catch(null),
});
const prospect = z.object({
  segment_id: z.string(), name: z.string(), headline: z.string(),
  location: z.string().optional().catch(undefined), since: z.string().regex(/^\d{4}-\d{2}$/).optional().catch(undefined),
  followers: z.string().regex(/^\d+$/).optional().catch(undefined),
  url: z.url({ protocol: /^https$/, hostname: /^(www\.)?linkedin\.com$/ }),
});
const progress = z.union([
  z.object({ profile }), query, z.object({ rejected: z.string() }),
  z.object({ reading: z.array(z.string()) }), z.object({ message: z.string() }),
]);
export const sessionId = z.uuid();
const status = z.enum(["running", "partial", "done", "failed"]);
export const saved = z.object({
  id: sessionId, startup_description: z.string(), model: z.string(), status,
  customer_profile: profile.nullish(), leads: z.array(lead.nullable().catch(null)),
  research_plan: z.object({
    sources: z.array(source).default([]), queries: z.array(query).default([]),
    prospects: z.array(prospect).default([]).catch([]),
  }).nullish(),
}).transform(({ leads, ...session }) => ({
  ...session, leads: leads.filter(item => item !== null), incomplete: leads.includes(null),
}));
export type Contact = z.infer<typeof contact>;
export type Lead = z.infer<typeof lead>;
export type Prospect = z.infer<typeof prospect>;
export type Segment = z.infer<typeof segment>;
export type Run = {
  id?: string;
  status: z.infer<typeof status>;
  profile?: z.infer<typeof profile>;
  sources: z.infer<typeof source>[];
  queries: z.infer<typeof query>[];
  rejected: string[];
  reading: string[];
  messages: string[];
  leads: Lead[];
  prospects: Prospect[];
  incomplete: boolean;
  error?: string;
};
export const initialRun: Run = {
  status: "running", sources: [], queries: [], rejected: [], messages: [], reading: [], leads: [], prospects: [], incomplete: false,
};

function postKey(link: string) {
  const url = new URL(link);
  if (!/^(?:(?:www|mobile)\.)?(?:twitter|x)\.com$/i.test(url.hostname)) return link;
  return url.pathname.match(/\/status\/(\d+)(?:\/|$)/)?.[1] ?? link;
}

export function ranked(leads: Lead[]) {
  const distinct = new Map<string, Lead>();
  for (const item of leads) {
    const key = postKey(item.source_url);
    if (!distinct.has(key)) distinct.set(key, item);
  }
  return [...distinct.values()].sort((a, b) =>
    b.score - a.score || (a.source_url < b.source_url ? -1 : 1));
}

export type Customer = { key: string; contact: Contact | null; top: Lead; more: Lead[] };

/** The strongest post wins each field. An email always keeps its own status and source. */
function mergeContacts(posts: Lead[]): Contact | null {
  const known = posts.flatMap(post => post.contact ?? []);
  if (!known.length) return null;
  const pick = <K extends keyof Contact>(key: K) => known.find(contact => contact[key] != null)?.[key];
  const mail = known.find(contact => contact.email);
  return {
    handle: pick("handle"), display_name: pick("display_name"), role: pick("role"),
    company: pick("company"), bio: pick("bio"), profile_url: pick("profile_url"), website: pick("website"),
    links: [...new Set(known.flatMap(contact => contact.links))],
    email: mail?.email, email_status: mail?.email_status, email_source: mail?.email_source,
    reach_via: known.some(contact => contact.reach_via === "email") ? "email" : pick("reach_via"),
  };
}

/** Expects ranked leads, so each person's first post is their strongest. */
export function customers(leads: Lead[]): Customer[] {
  const people = new Map<string, Omit<Customer, "contact">>();
  for (const item of leads) {
    const key = item.author ? item.source + ":" + item.author.toLowerCase() : item.source_url;
    const known = people.get(key);
    if (known) known.more.push(item);
    else people.set(key, { key, top: item, more: [] });
  }
  return [...people.values()].map(person => ({
    ...person, contact: mergeContacts([person.top, ...person.more]),
  }));
}

export function restore(data: z.infer<typeof saved>): Run {
  return {
    ...initialRun, id: data.id, status: data.status, incomplete: data.incomplete, profile: data.customer_profile ?? undefined,
    leads: ranked(data.leads), sources: data.research_plan?.sources ?? [],
    queries: data.research_plan?.queries ?? [],
    prospects: data.research_plan?.prospects ?? [],
  };
}

function logProgress(run: Run, value: z.infer<typeof progress>): Run {
  if ("profile" in value) return { ...run, profile: value.profile };
  if ("search" in value) return { ...run, queries: [...run.queries, value] };
  if ("rejected" in value) return { ...run, rejected: [...run.rejected, value.rejected] };
  if ("reading" in value) return { ...run, reading: [...run.reading, ...value.reading] };
  return { ...run, messages: [...new Set([...run.messages, value.message])] };
}

export const events = ["progress", "source", "lead", "prospect", "done", "error"] as const;
export function update(type: typeof events[number], data: unknown): (run: Run) => Run {
  switch (type) {
    case "progress": {
      const info = progress.parse(data);
      return run => logProgress(run, info);
    }
    case "source": {
      const choice = source.parse(data);
      return run => ({ ...run, sources: [...run.sources, choice] });
    }
    case "lead": {
      const item = lead.safeParse(data);
      if (!item.success) return run => ({ ...run, incomplete: true });
      return run => ({ ...run, leads: ranked([...run.leads, item.data]) });
    }
    case "prospect": {
      const people = z.array(prospect).catch([]).parse([data]);
      return run => ({ ...run, prospects: [...run.prospects, ...people] });
    }
    case "done": {
      const result = z.object({ status }).parse(data);
      return run => ({ ...run, status: result.status });
    }
    case "error": {
      const error = z.object({ message: z.string() }).parse(data);
      return run => ({ ...run, status: "failed", error: error.message });
    }
  }
}

export type Group = {
  segment: Segment | null;
  items: Customer[];
  mean: number | null;
};

export function groups(run: Run): Group[] {
  const segments = run.profile?.segments ?? [];
  const byId = new Map<string | null, Customer[]>(segments.map(s => [s.id, []]));
  const unclassified: Customer[] = [];
  byId.set(null, unclassified);
  for (const item of customers(run.leads)) {
    const group = byId.get(item.top.segment_id ?? null) ?? unclassified;
    group.push(item);
  }
  const rows = unclassified.length ? [...segments, null] : segments;
  return rows.map(segment => {
    const items = byId.get(segment?.id ?? null) ?? [];
    const sum = items.reduce((n, item) => n + item.top.score, 0);
    return { segment, items, mean: items.length ? sum / items.length : null };
  });
}

export function recommendation(run: Run, rows: Group[]) {
  if (run.incomplete || run.status !== "done" || run.leads.some(item => item.score_breakdown?.mode !== "full")) {
    return null;
  }
  const candidates = rows.filter(row => row.segment && row.items.length >= 2);
  const [first, next] = candidates.sort((a, b) =>
    Number(b.mean) - Number(a.mean) || b.items.length - a.items.length);
  if (!first || !next) return null;
  if (first.mean === next.mean && first.items.length === next.items.length) return "tie";
  return first.segment;
}
