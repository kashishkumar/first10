import { useEffect, useRef, useState } from "react";
import { z } from "zod";
import { events, initialRun, restore, saved, sessionId, update, type Run } from "./research";

const endpoint = process.env.NEXT_PUBLIC_API_URL ?? "";
type SetRun = (change: (run: Run) => Run) => void;
const failures = new Map([
  [404, "That saved run was not found."],
  [422, "Check your idea and model, then try again."],
  [429, "All three search slots are busy. Try again in a minute."],
  [503, "Saved runs are temporarily unavailable. Please try again shortly."],
]);

async function request(path: string, init: RequestInit, timeout = 15000): Promise<unknown> {
  if (!endpoint) throw new Error("The research API address is missing.");
  const response = await fetch(endpoint + "/research" + path, {
    ...init, cache: "no-store", signal: AbortSignal.timeout(timeout),
  });
  if (!response.ok) throw new Error(failures.get(response.status) ?? "Research is unavailable. Try again later.",
    { cause: response.status });
  return response.json();
}

export async function lookupEmail(id: string, ownerKey: string, url: string) {
  const data = await request("/" + id + "/email", {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: "Bearer " + ownerKey },
    body: JSON.stringify({ url }),
  }, 35000);
  return z.object({ email: z.email().nullable() }).parse(data).email;
}

function failure(error: unknown) {
  if (error instanceof Error && error.constructor === Error) return error.message;
  return "Couldn’t load research. Check your connection and try again.";
}

function applyMessage(
  type: typeof events[number],
  event: MessageEvent,
  seen: Set<string>,
  change: SetRun,
) {
  if (seen.has(event.lastEventId)) return;
  if (event.lastEventId) seen.add(event.lastEventId);
  if (typeof event.data !== "string") throw new Error();
  change(update(type, JSON.parse(event.data)));
}

function subscribe(id: string, change: SetRun, onFallback: () => void) {
  const stream = new EventSource(endpoint + "/research/" + id + "/events");
  const seen = new Set<string>();
  let closed = false;
  const close = () => { closed = true; stream.close(); clearTimeout(timer); };
  const stop = (error: string) => { close(); change(run => ({ ...run, status: "failed", error })); };
  const timer = setTimeout(() => { stop("The stream stopped responding. Reload to check saved results."); }, 80000);
  const handle = (type: typeof events[number], event: Event) => {
    if (closed) return;
    if (!(event instanceof MessageEvent)) {
      if (stream.readyState === EventSource.CLOSED) { close(); onFallback(); }
      return;
    }
    try {
      applyMessage(type, event, seen, change);
      if (type === "done" || type === "error") close();
    } catch { stop("A research update couldn’t be read. Reload to check saved results."); }
  };
  for (const type of events) stream.addEventListener(type, event => { handle(type, event); });
  return close;
}

type View = { kind: "home" } | { kind: "loading" } | { kind: "error"; message: string; idea?: string; model?: string }
  | { kind: "live" | "replay"; idea: string; model: string; run: Run };

async function replay(id: string): Promise<View> {
  if (!sessionId.safeParse(id).success) return { kind: "error", message: "Invalid saved run link." };
  const data = saved.parse(await request("/" + id, {}));
  return { kind: "replay", idea: data.startup_description, model: data.model, run: restore(data) };
}

function recover(id: string, active: { current: boolean }, setView: (v: View | ((p: View) => View)) => void) {
  void replay(id).then(view => { if (active.current) setView(view); }).catch(() => {
    if (active.current) {
      setView(p => p.kind === "live"
        ? { ...p, run: { ...p.run, status: "failed", error: "Connection lost. Reload to check saved results." } } : p);
    }
  });
}

export function useResearch() {
  const [view, setView] = useState<View>({ kind: "home" });
  const active = useRef(true);
  const close = useRef<() => void>(undefined);
  useEffect(() => {
    active.current = true;
    let ignore = false;
    const id = new URLSearchParams(location.search).get("run");
    if (id !== null) {
      void Promise.resolve().then(() => {
        if (ignore) return;
        setView({ kind: "loading" });
        return replay(id).then(result => { if (!ignore) setView(result); });
      }).catch((error: unknown) => { if (!ignore) setView({ kind: "error", message: failure(error) }); });
    }
    return () => { ignore = true; active.current = false; close.current?.(); };
  }, []);
  async function start(idea: string, model: string) {
    setView({ kind: "live", idea, model, run: initialRun });
    try {
      const response = await request("", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ startup_description: idea, model }) });
      if (!active.current) return;
      const { id, owner_key } = z.object({ id: sessionId, owner_key: z.string().optional() }).parse(response);
      history.replaceState(null, "", "?run=" + id);
      setView({ kind: "live", idea, model, run: { ...initialRun, id, ownerKey: owner_key } });
      close.current = subscribe(
        id,
        apply => { setView(p => p.kind === "live" ? { ...p, run: apply(p.run) } : p); },
        () => { recover(id, active, setView); },
      );
    } catch (error) { setView({ kind: "error", idea, model, message: failure(error) }); }
  }
  return { view, start };
}
