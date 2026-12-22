import { expect, test } from "bun:test";
import { customers, groups, initialRun, ranked, recommendation, restore, saved, update, type Run } from "../app/research";
import recorded from "./restaurant.json";

const session = saved.parse(recorded);
const run = restore(session);
const sample = run.leads[0];
if (!sample?.score_breakdown) throw new Error("Missing score fixture");
const full = sample.score_breakdown;

test("immediate out-of-order updates, duplicate URLs and replay agree", () => {
  let live = update("progress", { profile: session.customer_profile })(initialRun);
  for (const item of [...run.leads].reverse()) live = update("lead", item)(live);
  live = update("lead", sample)(live);
  expect(live.leads).toEqual(session.leads);
  expect(groups(live)).toEqual(groups(run));
  expect(groups(live).map(row => [row.items.length, row.mean])).toEqual([[4,52],[1,36],[1,56]]);
  expect(groups(live)[0]?.items[0]?.top.source_url).toContain("/TimeTrackingSoftware/");
});

test("empty groups have no mean and ambiguous assignments stay unclassified", () => {
  const rows = groups({ ...run, leads: [{ ...sample, segment_id: "unknown" }] });
  expect(rows.map(row => row.mean)).toEqual([null, null, 56]);
  expect(rows[2]?.segment).toBeNull();
});

function compare(scores: number[], status: Run["status"] = "done", partial = false) {
  const leads = run.leads.slice(0, scores.length).map((item, i) => ({
    ...item, segment_id: i < 2 ? "owner" : "manager", score: scores[i] ?? 0,
    score_breakdown: partial && i === 0 ? { ...full, mode: "partial" as const, semantic: null } : full,
  }));
  const current = { ...run, status, leads: ranked(leads) };
  return recommendation(current, groups(current));
}

test("compare means, then count, leaving unresolved ties visible", () => {
  expect(compare([40,50,45,45])).toBe("tie");
  expect(compare([40,50,45,45,45])).toMatchObject({id: "manager"});
  expect(compare([40,50,45,45,44])).toMatchObject({id: "owner"});
});

test("sparse, running, failed and partial results never recommend", () => {
  expect(compare([80,80,35])).toBeNull();
  for (const state of ["running","failed","partial"] as const) expect(compare([80,80,35,40], state)).toBeNull();
  expect(compare([80,80,35,40], "done", true)).toBeNull();
});

test("replay preserves displayed scores and distinguishes zero from missing similarity", () => {
  for (const [score, semantic] of [[73,70],[52,0],[74,null]] as const) {
    const mode = semantic === null ? "partial" : "full";
    const score_breakdown = { ...full, explicit: 80, semantic, context: 60, mode };
    const next = update("lead", { ...sample, score, score_breakdown })(initialRun);
    expect(next.leads[0]).toMatchObject({ score, score_breakdown: { semantic, mode } });
  }
});

test("legacy sessions preserve evidence without synthesizing a breakdown", () => {
  const legacy = { ...sample, score_breakdown: undefined, segment_id: undefined };
  const old = restore(saved.parse({ ...recorded, customer_profile: {}, leads: [legacy] }));
  expect(old.leads[0]?.evidence).toEqual(sample.evidence);
  expect(old.leads[0]?.score_breakdown).toBeUndefined();
  expect(groups(old)[0]?.segment).toBeNull();
});

test("unsafe links and absent evidence are skipped without losing valid results", () => {
  const unsafe = { ...sample, source_url: "javascript:alert(1)" };
  const live = update("lead", unsafe)(run);
  expect(live.leads).toEqual(run.leads);
  expect(live.incomplete).toBe(true);
  const previous = restore(saved.parse({ ...session, leads: [unsafe, sample, { ...sample, evidence: [] }] }));
  expect(previous.leads).toEqual([sample]);
  expect(previous.incomplete).toBe(true);
});

test("prospects stay separate from leads, live and on replay", () => {
  const person = { segment_id: "owner", name: "Jane Doe", headline: "Owner", url: "https://linkedin.com/in/example" };
  const live = update("prospect", person)(run);
  expect(live.prospects).toEqual([person]);
  expect(live.leads).toEqual(run.leads);
  expect(update("prospect", { ...person, url: "https://evil.test/in/x" })(run).prospects).toEqual([]);
  expect(restore(saved.parse({ ...recorded, research_plan: { prospects: [person] } })).prospects).toEqual([person]);
  expect(run.prospects).toEqual([]);
});

test("post ID deduplication leaves the emitted X link intact", () => {
  const links = ["https://x.com/i/status/42", "https://twitter.com/i/status/42?s=1"];
  const rows = ranked(links.map(source_url => ({ ...sample, source_url })));
  expect(rows).toHaveLength(1);
  expect(links).toContain(rows[0]?.source_url ?? "");
});

test("posts by one account become one customer and count once", () => {
  const email = { email: "j@acme.com", email_status: "public", email_source: "post" };
  let live = initialRun;
  for (const [url, score, author, contact] of [
    ["https://github.com/a/b/issues/1", 60, "JDoe", email],
    ["https://github.com/a/b/issues/2", 90, "jdoe", { handle: "jdoe", display_name: "Jane Doe" }],
    ["https://github.com/a/b/issues/3", 70, "other", { handle: "other", email: "bad",
      profile_url: "javascript:alert(1)", website: "https://[email hidden]", links: ["nope"] }],
    ["https://github.com/a/b/issues/4", 60, "third", { display_name: "Sam Poe", website: "https://[email hidden]" }],
  ] as const) live = update("lead", { ...sample, source: "github.com", source_url: url, score, author, contact })(live);
  const [jane, other, third] = customers(live.leads);
  expect(jane).toMatchObject({ top: { score: 90 }, more: [{ score: 60 }], contact: { display_name: "Jane Doe", email: "j@acme.com", email_source: "post" } });
  expect(other).toMatchObject({ top: { score: 70 }, contact: null });
  expect(third?.contact?.display_name).toBe("Sam Poe");
  expect(third?.contact?.website).toBeUndefined();
  expect(live.incomplete).toBe(false);
  expect(groups(live)[0]).toMatchObject({ mean: 220 / 3 });
});
