"use client";

import { ChevronRight, Loader2, MessageSquare, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";

import { QUESTIONS } from "@/app/chat/questions";
import { Composer } from "@/components/composer";
import { Markdown } from "@/components/markdown";
import { ResultCard } from "@/components/result-card";
import { RunTimeline } from "@/components/run-timeline";
import { ErrorState, Loading } from "@/components/states";
import { api, type ChatSummary, type ChatTurn, type SourceRow } from "@/lib/api";
import type { ChartSpec } from "@/lib/charts";
import { currentStep, toStages } from "@/lib/steps";
import { useRun } from "@/lib/use-run";
import { cn } from "@/lib/utils";

const HINT = "Answers come from the semantic model, as you're allowed to see it";

/** How the answer was worked out, loaded only when someone opens it. */
function ReasoningTrace({ runId }: { runId: string }) {
  const [open, setOpen] = useState(false);
  return (
    <details onToggle={(e) => setOpen(e.currentTarget.open)} className="group">
      <summary className="inline-flex cursor-pointer list-none items-center gap-1 text-xs text-muted-foreground hover:text-foreground [&::-webkit-details-marker]:hidden">
        <ChevronRight className="size-3 transition-transform group-open:rotate-90" aria-hidden /> See reasoning trace
      </summary>
      {open && <TraceSteps runId={runId} />}
    </details>
  );
}

function TraceSteps({ runId }: { runId: string }) {
  const { events } = useRun(runId);
  const stages = toStages(events);
  return <div className="mt-2">{stages.length ? <RunTimeline stages={stages} active={false} /> : <Loading />}</div>;
}

/** An answer still being worked out: what Nova is doing, and each result as it's shown. */
function LiveAnswer({ runId, onDone, onUse }: { runId: string; onDone: () => void; onUse?: (chart: ChartSpec) => void }) {
  const { events, run, lost } = useRun(runId);
  const status = run?.status;
  useEffect(() => { if (status && status !== "running") onDone(); }, [status, onDone]);
  const stages = toStages(events);
  const current = currentStep(stages);
  const results = events.filter((event) => event.event === "result" && event.chart);
  return (
    <div className="space-y-3">
      <p className="flex items-center gap-2 text-xs text-muted-foreground" aria-live="polite">
        <Loader2 className="size-3.5 animate-spin text-primary" aria-hidden />
        {lost ? "Reconnecting…" : `${current?.step.label ?? "Thinking"}…`}
      </p>
      {stages.length > 0 && (
        <details className="group">
          <summary className="inline-flex cursor-pointer list-none items-center gap-1 text-xs text-muted-foreground hover:text-foreground [&::-webkit-details-marker]:hidden">
            <ChevronRight className="size-3 transition-transform group-open:rotate-90" aria-hidden /> See reasoning trace
          </summary>
          <div className="mt-2"><RunTimeline stages={stages} active /></div>
        </details>
      )}
      {results.map((event) => <ResultCard key={event.id} chart={event.chart!} explanation={event.explanation} onUse={onUse} />)}
    </div>
  );
}

/** One question and its answer. `onUse` lets each result be taken somewhere, such as a workbook tab. */
export function Turn({ turn, onDone, onUse }: { turn: ChatTurn; onDone: () => void; onUse?: (chart: ChartSpec) => void }) {
  const result = turn.result;
  return (
    <section className="space-y-3" aria-label={turn.prompt}>
      <div className="flex justify-end">
        <p className="max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-md bg-accent px-3.5 py-2 text-[13px] leading-relaxed">{turn.prompt}</p>
      </div>
      {turn.status === "running" ? <LiveAnswer runId={turn.run_id} onDone={onDone} onUse={onUse} /> : (
        <div className="space-y-3">
          <ReasoningTrace runId={turn.run_id} />
          {result?.results?.map((shown, index) => <ResultCard key={index} chart={shown.chart} explanation={shown.explanation} onUse={onUse} />)}
          {result?.answer && <div className="text-[13px] leading-relaxed"><Markdown>{result.answer}</Markdown></div>}
          {result?.error && <p className="text-xs text-destructive" role="alert">{result.error}</p>}
          {turn.status === "interrupted" && <p className="text-xs text-muted-foreground">This answer was cut off when Nova restarted. Ask again.</p>}
        </div>
      )}
    </section>
  );
}

function Conversations({ chats, active }: { chats: ChatSummary[]; active: string | null }) {
  return (
    <aside className="hidden w-64 shrink-0 flex-col border-r border-border bg-card lg:flex" aria-label="Conversations">
      <div className="flex h-14 items-center border-b border-border px-3">
        <Link href="/chat" className="inline-flex h-8 w-full items-center gap-2 rounded-lg border border-border px-2.5 text-xs font-medium shadow-card hover:bg-muted">
          <Plus className="size-3.5" aria-hidden /> New chat
        </Link>
      </div>
      <nav className="flex-1 overflow-auto p-2">
        {chats.length === 0 && <p className="px-2 py-1.5 text-xs text-muted-foreground">Your conversations appear here.</p>}
        {chats.map((chat) => (
          <Link key={chat.thread_id} href={`/chat/${chat.thread_id}`} aria-current={chat.thread_id === active ? "page" : undefined}
            className={cn("flex items-center gap-2 rounded-lg px-2 py-1.5 text-xs text-muted-foreground hover:bg-muted hover:text-foreground",
              chat.thread_id === active && "bg-accent text-primary hover:bg-accent hover:text-primary")}>
            <MessageSquare className="size-3.5 shrink-0" aria-hidden /> <span className="truncate">{chat.title}</span>
          </Link>
        ))}
      </nav>
    </aside>
  );
}

function Start({ onSend }: { onSend: (text: string) => void }) {
  const [sources, setSources] = useState<SourceRow[]>([]);
  useEffect(() => { api.sources().then(setSources).catch(() => undefined); }, []);
  const questions = sources.flatMap((source) => (source.skill ? QUESTIONS[source.slug] ?? [] : []));
  return (
    <div className="mx-auto flex h-full max-w-2xl flex-col justify-center px-6 py-12">
      <h1 className="text-center text-[26px] font-semibold tracking-tight">Ask anything about your data</h1>
      <p className="mt-2 text-center text-sm text-muted-foreground">Every answer is a query of the semantic model, so it uses the same definitions as your dashboards.</p>
      <Composer className="mt-8" onSend={onSend} autoFocus hint={HINT} />
      {questions.length > 0 && (
        <div className="mt-5 flex flex-wrap justify-center gap-2">
          {questions.map((question) => (
            <button key={question} type="button" onClick={() => onSend(question)}
              className="rounded-full border border-border bg-card px-3 py-1.5 text-xs text-muted-foreground shadow-card hover:border-primary hover:text-foreground">
              {question}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/** Analytics Chat: a conversation with Nova about the data, answered from the semantic layer. */
export function ChatView({ threadId }: { threadId: string | null }) {
  const router = useRouter();
  const [turns, setTurns] = useState<ChatTurn[] | null>(threadId ? null : []);
  const [error, setError] = useState<string | null>(null);
  const [chats, setChats] = useState<ChatSummary[]>([]);
  const [sending, setSending] = useState(false);

  const load = useCallback(() => {
    if (!threadId) return;
    api.chat(threadId).then((conversation) => setTurns(conversation.turns)).catch((cause) => setError(cause.message));
  }, [threadId]);
  const refreshChats = useCallback(() => { api.chats().then(setChats).catch(() => undefined); }, []);
  useEffect(load, [load]);
  useEffect(refreshChats, [refreshChats, threadId]);

  const finished = useCallback(() => { load(); refreshChats(); }, [load, refreshChats]);
  const busy = sending || Boolean(turns?.some((turn) => turn.status === "running"));

  async function send(prompt: string) {
    setSending(true);
    setError(null);
    try {
      const started = await api.ask(prompt, threadId);
      if (!threadId) {
        router.push(`/chat/${started.thread_id}`);
        return;
      }
      setTurns((current) => [...(current ?? []), { run_id: started.run_id, prompt, status: "running", started_at: new Date().toISOString(),
        finished_at: null, result: null }]);
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="flex h-full min-h-0">
      <Conversations chats={chats} active={threadId} />
      <div className="flex min-w-0 flex-1 flex-col">
        {!threadId ? <Start onSend={send} /> : (
          <>
            <header className="flex h-14 shrink-0 items-center gap-2 border-b border-border bg-card px-4 sm:px-6">
              <MessageSquare className="size-4 text-muted-foreground" aria-hidden />
              <h1 className="truncate text-[15px] font-semibold tracking-tight">{turns?.[0]?.prompt ?? "Chat"}</h1>
            </header>
            <div className="min-h-0 flex-1 overflow-auto">
              <div className="mx-auto max-w-3xl space-y-8 px-4 py-6 sm:px-6">
                {error && <ErrorState message={error} />}
                {turns === null && !error && <Loading />}
                {turns?.map((turn) => <Turn key={turn.run_id} turn={turn} onDone={finished} />)}
              </div>
            </div>
            <div className="shrink-0 px-4 pb-4 sm:px-6">
              <Composer className="mx-auto max-w-3xl" onSend={send} disabled={busy} hint={HINT}
                placeholder={busy ? "Nova is answering…" : "Ask a follow-up…"} />
            </div>
          </>
        )}
      </div>
    </div>
  );
}
