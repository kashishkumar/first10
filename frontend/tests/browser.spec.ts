import { test, expect, type Page } from "@playwright/test";
import session from "./restaurant.json";

const home = "http://localhost:3000/";
test.use({ channel: "chrome", permissions: ["clipboard-read", "clipboard-write"] });
const headers = { "Access-Control-Allow-Origin": "*" };

for (const [label, id] of [
  ["Claude Opus 5.5", "anthropic/claude-opus-5.5"],
  ["GPT-6.3 Astra", "openai/gpt-6.3-astra"],
] as const) {
  test(`sends the selected research model for ${label}`, async ({ page }) => {
    await page.route("**/research", route => route.fulfill({ status: 429, headers }));
    await page.goto(home);
    const picker = page.getByLabel("Research model");
    await expect(picker).toHaveValue("anthropic/claude-opus-5.6");
    await picker.selectOption({ label });
    await page.getByRole("textbox").fill("Staff scheduling for small restaurants");
    const sent = page.waitForRequest(req => req.method() === "POST" && req.url().endsWith("/research"));
    await page.getByRole("button", { name: "Find leads" }).click();
    expect((await sent).postDataJSON()).toMatchObject({ model: id });
    await expect(page.getByLabel("Research model")).toHaveValue(id);
  });
}

function event(type: string, data: unknown) {
  return "event: " + type + "\ndata: " + JSON.stringify(data) + "\n\n";
}

async function stream(page: Page, body: string, owner_key?: string) {
  await page.route("**/research", route => route.fulfill({ json: { id: session.id, owner_key }, headers }));
  await page.route("**/events", route => route.fulfill({ body, contentType: "text/event-stream", headers }));
  await page.goto(home);
  await page.getByText("Restaurant shifts").click();
  await page.getByRole("button", { name: "Find leads" }).click();
}

test("stream, deduplicate and replay with no new searches", async ({ page }) => {
  const items = session.leads;
  const data = event("progress", { profile: session.customer_profile })
    + ("id: 9\n" + event("progress", session.research_plan.queries[0])).repeat(2)
    + "id: \n"
    + event("progress", { message: "X unavailable" })
    + event("progress", { rejected: items[0]?.source_url })
    + [...items].reverse().map(item => event("lead", item)).join("")
    + event("lead", items[0]) + event("done", { status: "partial" });
  await stream(page, data);
  await expect(page.getByText("X unavailable")).toBeVisible();
  await expect(page.getByText("Partial results")).toBeVisible();
  await expect(page.getByText(/0 sources/)).toHaveText("· 0 sources · 1 query");
  await expect(page.locator("article")).toHaveCount(6);
  const posts = page.getByRole("link", { name: "Open original post" });
  const urls = await posts.evaluateAll(nodes => nodes.map(node => node.getAttribute("href")));
  expect(urls).toEqual(items.map(item => item.source_url));
  await page.getByRole("button", { name: /Owner-operators/ }).click();
  await expect(posts).toHaveCount(4);
  await expect(page.getByText("Mean score 52")).toBeVisible();
  await page.locator("article").first().getByText("Evidence", {exact: true}).click();
  await expect(page.getByText("Semantic relevance").first()).toBeVisible();
  const requests: string[] = [];
  await page.route("**/research**", route => {
    requests.push(route.request().method() + " " + new URL(route.request().url()).pathname);
    return route.fulfill({ json: session, headers });
  });
  await page.reload();
  await expect(page.getByText("Previous run")).toBeVisible();
  await expect(posts).toHaveCount(6);
  expect(await posts.evaluateAll(nodes => nodes.map(node => node.getAttribute("href")))).toEqual(urls);
  expect(requests).toEqual(["GET /research/" + session.id]);
  await page.getByRole("button", { name: "Copy conversation starter" }).first().click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(items[0]?.suggested_message);
  await page.getByRole("button", { name: "New search" }).click();
  await expect(page.getByRole("textbox")).toBeVisible();
});

test("shows reported, inferred and unavailable locations on distinct people", async ({ page }) => {
  const person = { name: "Jane Doe", headline: "Owner", segment_id: "owner", url: "https://linkedin.com/in/example" };
  await stream(page, event("progress", { profile: session.customer_profile })
    + event("prospect", { ...person, location: "Penang, Malaysia" })
    + event("prospect", { ...person, name: "Alex Doe", url: person.url + "2", inferred_location: "Paris, France" })
    + event("prospect", { ...person, name: "Jo Doe", url: person.url + "3", since: "2025-19" })
    + event("done", { status: "done" }));
  await expect(page.getByText("Penang, Malaysia")).toBeVisible();
  await expect(page.getByText("Paris, France (inferred)")).toBeVisible();
  await expect(page.getByText("Location unavailable")).toBeVisible();
  const card = page.getByRole("listitem").filter({ hasText: "Jane Doe" });
  await expect(card).toContainText("Independent restaurant owner");
  await expect(card).toContainText("Building the weekly schedule around changing availability");
  const link = card.getByRole("link", { name: "Contact Jane Doe on LinkedIn" });
  await expect(link).toHaveAttribute("href", person.url);
  await expect(link.locator("svg")).toBeVisible();
});

test("only the initiating view can look up an eligible person's verified email", async ({ page }) => {
  const person = { name: "Jane Doe", headline: "Owner", segment_id: "owner",
    url: "https://linkedin.com/in/example", can_lookup_email: true };
  const key = "live-test-key";
  let calls = 0;
  await page.route("**/research/*/email", route => {
    calls++;
    expect(route.request().headers().authorization).toBe("Bearer " + key);
    expect(route.request().postDataJSON()).toEqual({ url: person.url });
    if (calls === 1) return route.fulfill({ status: 503, headers });
    return route.fulfill({ json: { email: "jane@diner.test" }, headers });
  });
  await stream(page, event("prospect", person) + event("done", { status: "done" }), key);
  const button = page.getByRole("button", { name: /Find verified work email/ });
  await expect(button).toBeVisible();
  expect(page.url()).not.toContain(key);
  expect(calls).toBe(0);
  await button.click();
  await page.getByRole("button", { name: "Retry email lookup" }).click();
  await expect(page.getByRole("link", { name: "jane@diner.test" })).toHaveAttribute("href", "mailto:jane@diner.test");
  await page.route("**/research/" + session.id, route => route.fulfill({
    json: { ...session, research_plan: { prospects: [person] }, owner_key: key }, headers,
  }));
  await page.reload();
  await expect(page.getByText("Jane Doe")).toBeVisible();
  await expect(button).toHaveCount(0);
  await expect(page.locator('a[href^="mailto:"]')).toHaveCount(0);
  expect(calls).toBe(2);
});

test("expired email access cannot be retried", async ({ page }) => {
  const person = { name: "Jane Doe", headline: "Owner", segment_id: "owner",
    url: "https://linkedin.com/in/example", can_lookup_email: true };
  await page.route("**/research/*/email", route => route.fulfill({ status: 404, headers }));
  await stream(page, event("prospect", person) + event("done", { status: "done" }), "test-key");
  await page.getByRole("button", { name: /Find verified work email/ }).click();
  await expect(page.getByText("Email lookup expired")).toBeVisible();
  await expect(page.getByRole("button", { name: "Retry email lookup" })).toHaveCount(0);
});

test("empty completed run differs from failed search", async ({ page }) => {
  await stream(page, event("done", { status: "done" }));
  await expect(page.getByText("No matches yet")).toBeVisible();
  await expect(page.getByText("X unavailable")).toHaveCount(0);
});

test("JSON error ends the stream and retains results", async ({ page }) => {
  await stream(page, event("lead", session.leads[0]) + event("error", { message: "Search interrupted" }));
  await expect(page.locator("main").getByRole("alert")).toHaveText("Search interrupted");
  await expect(page.locator("article")).toHaveCount(1);
});

test("mobile partial score remains distinct from run status", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 660 });
  const item = session.leads[0];
  const score_breakdown = { ...item?.score_breakdown, mode: "partial", semantic: null,
    weights: { explicit: 5/7, semantic: 0, context: 2/7 }, embedding_model: null };
  await stream(page, event("lead", { ...item, score_breakdown }) + event("done", { status: "done" }));
  await expect(page.getByText("Search complete")).toBeVisible();
  await page.getByText("Partial score").click();
  await expect(page.getByText("Unavailable", { exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.body.scrollWidth)).toBe(320);
});
