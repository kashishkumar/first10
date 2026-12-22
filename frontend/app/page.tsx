"use client";

import { useRef, useState } from "react";
import { ArrowRight, ChevronDown, CircleHelp, Cpu, History, Plus, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { defaultModel, models } from "./research";
import { useResearch } from "./session";
import { Results } from "./results";

const examples = [
  ["Invoice reminders", "I’m exploring a way to follow up on overdue invoices without awkward emails."],
  ["Agent testing", "A tool that tests AI agents before they ship"],
  ["Restaurant shifts", "Staff scheduling for small restaurants"],
];

function HowItWorks() {
  const dialog = useRef<HTMLDialogElement>(null);
  return <>
    <Button variant="ghost" onClick={() => { dialog.current?.showModal(); }} aria-label="How it works">
      <CircleHelp/><span className="hidden sm:inline">How it works</span>
    </Button>
    <dialog ref={dialog} aria-labelledby="help-title" className="m-auto max-w-[min(92vw,440px)] rounded-3xl p-7 backdrop:bg-black/25">
      <div className="flex items-center justify-between">
        <h2 id="help-title" className="font-serif text-3xl">How it works</h2>
        <Button size="icon" variant="ghost" aria-label="Close" onClick={() => { dialog.current?.close(); }}><X/></Button>
      </div>
      <ol className="mt-5 grid list-decimal gap-4 pl-5 text-sm leading-relaxed marker:font-semibold">
        <li>Describe your product and the problem it solves. Leave the audience open if you’re unsure.</li>
        <li>First10 proposes customer groups and searches public posts. It checks each quote against the author’s words.</li>
        <li>Compare groups and expand a score to see the evidence. Scores help prioritize interviews. They can’t predict purchases or market size.</li>
        <li>Read the original post before reaching out. First10 drafts a question and never sends it.</li>
      </ol>
      <p className="mt-6 text-sm text-muted-foreground">Anyone with a run link can view its description and results. Leave out private details.</p>
    </dialog>
  </>;
}

function Header({ home }: { home: boolean }) {
  return <header className="mx-auto flex w-full max-w-7xl items-center justify-between px-5 py-6 sm:px-10">
    <form action="/" id="new-search"><button className="flex items-center gap-2 text-[25px] font-bold tracking-[-.065em]">
      <span className="logo"/>First10
    </button></form>
    <nav className="flex items-center gap-2 text-sm font-medium">
      <HowItWorks/>
      {home ? <a className="nav-link" href="?run=4267c497-15f1-46cd-ba55-18832f087272">
        <History size={16}/>Previous run
      </a> : <button className="nav-link" form="new-search"><Plus size={16}/>New search</button>}
    </nav>
  </header>;
}

function Composer({ start, seed = "", model = defaultModel }: {
  start: (idea: string, model: string) => Promise<void>; seed?: string; model?: string;
}) {
  const [idea, setIdea] = useState(seed);
  const [selected, select] = useState(model);
  const input = useRef<HTMLTextAreaElement>(null);
  return <div className="mx-auto w-full max-w-[690px]">
    <form className="composer" onSubmit={event => {
      event.preventDefault();
      if (idea.trim()) void start(idea.trim(), selected);
      else input.current?.focus();
    }}>
      <textarea ref={input} required maxLength={2000} value={idea} onChange={e => { setIdea(e.target.value); }}
        aria-label="Describe your startup" placeholder="Describe your idea, who it helps, and the problem it solves…"
        onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
          e.preventDefault(); e.currentTarget.form?.requestSubmit();
        }}}/>
      <div className="flex items-center justify-between gap-2">
        <label className="relative flex min-h-10 items-center gap-1.5 px-1 text-[13px] text-muted-foreground sm:px-2">
          <Cpu size={16} className="hidden xs:block"/>{models.get(selected)} <ChevronDown size={14}/>
          <select aria-label="Research model" value={selected} onChange={e => { select(e.target.value); }}
            className="absolute inset-0 w-full cursor-pointer opacity-0">
            {Array.from(models, ([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select>
        </label>
        <Button type="submit" className="h-11 rounded-xl px-4 sm:px-5">Find leads <ArrowRight/></Button>
      </div>
    </form>
    <div className="mt-5 flex flex-wrap items-center justify-center gap-2 text-[13px] text-muted-foreground">
      <span className="mr-1">Try</span>
      {examples.map(([label, value]) => <button className="example" key={label}
        onClick={() => { setIdea(value ?? ""); input.current?.focus(); }}>{label}</button>)}
    </div>
  </div>;
}

export default function Home() {
  const { view, start } = useResearch();
  if (view.kind === "loading") return <p role="status" className="mt-24 text-center">Loading previous run…</p>;
  if (view.kind === "live" || view.kind === "replay") {
    return <><Header home={false}/><Results {...view}/></>;
  }
  const error = view.kind === "error" ? view : undefined;
  return <div className="landing">
    <Header home/>
    <main className="hero">
      <h1>Who’s asking for<br/><em>what you’re building?</em></h1>
      <p className="mx-auto mb-8 mt-5 max-w-[490px] text-pretty leading-relaxed text-muted-foreground sm:text-lg">
        Search public posts for up to 10 people who already talk about the problem you solve.
      </p>
      {error && <p role="alert">{error.message}</p>}
      <Composer start={start} seed={error?.idea} model={error?.model}/>
    </main>
    <footer className="pb-7 text-center text-xs text-muted-foreground">Public posts only · You decide who to contact</footer>
  </div>;
}
