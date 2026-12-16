"use client";

import { ArrowUp, CheckCircle2, Loader2, Maximize2, Minimize2, Plus, ShieldAlert, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";

import { Welcome } from "@/app/builder/welcome";
import { Skeleton } from "@/components/charts/chart";
import { Dashboard } from "@/components/dashboard";
import { ProgressSteps } from "@/components/progress-steps";
import { RunTimeline } from "@/components/run-timeline";
import { EmptyState, ErrorState, Loading } from "@/components/states";
import { TimingPanel } from "@/components/timing-panel";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { api, type RunListItem } from "@/lib/api";
import { toMilestones, toStages } from "@/lib/steps";
import { useNow, useRun } from "@/lib/use-run";
import { cn } from "@/lib/utils";

type Tab = "progress" | "timing";

function Status({ status, hasDashboard, warnings }: { status?: string; hasDashboard: boolean; warnings: number }) {
  if (status === "running" && hasDashboard) return <Badge variant="primary"><Loader2 className="size-3 animate-spin" /> Checks running</Badge>;
  if (status === "running") return <Badge variant="primary"><Loader2 className="size-3 animate-spin" /> Building</Badge>;
  if (status === "partial") return <Badge variant="warning"><TriangleAlert className="size-3" /> Stopped by its budget</Badge>;
  if (status === "failed" || status === "interrupted") return <Badge variant="destructive"><ShieldAlert className="size-3" /> Not finished</Badge>;
  if (status === "finished" && warnings) return <Badge variant="warning"><TriangleAlert className="size-3" /> Finished with warnings</Badge>;
  if (status === "finished") return <Badge variant="success"><CheckCircle2 className="size-3" /> Done</Badge>;
  return null;
}

/** Before any chart exists: the shape of a dashboard, so the page is never blank. */
function CanvasPlaceholder() {
  return (
    <div className="space-y-3 p-4" aria-hidden>
      <div className="grid grid-cols-4 gap-3">
        {[0, 1, 2, 3].map((index) => (
          <div key={index} className="h-28 rounded-xl border border-border bg-card p-4 shadow-card">
            <div className="skeleton h-3 w-24 rounded" /><div className="skeleton mt-4 h-8 w-32 rounded-md" />
          </div>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-3">
        {[0, 1].map((index) => (
          <div key={index} className="h-80 rounded-xl border border-border bg-card p-4 shadow-card">
            <div className="skeleton mb-4 h-3 w-40 rounded" /><div className="h-64"><Skeleton kpi={false} /></div>
          </div>
        ))}
      </div>
    </div>
  );
}

export function Builder() {
  const router = useRouter();
  const threadFromUrl = useSearchParams().get("thread");

  const [threadId, setThreadId] = useState<string | null>(threadFromUrl);
  const [runId, setRunId] = useState<string | null>(null);
  const [history, setHistory] = useState<RunListItem[]>([]);
  const [knownSlug, setKnownSlug] = useState<string | null>(null);
  const [prompt, setPrompt] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [wide, setWide] = useState(false);
  const [tab, setTab] = useState<Tab>("progress");
  const { events, run, lost } = useRun(runId);

  const status = run?.status;
  const running = Boolean(runId) && (!run || status === "running");
  const now = useNow(running);
  const stages = useMemo(() => toStages(events), [events]);
  const milestones = useMemo(() => toMilestones(events, status, now), [events, status, now]);
  const result = run?.result;
  const elapsed = run ? (running ? (now - new Date(run.started_at).getTime()) / 1000 : run.wall_seconds) : 0;

  // The dashboard arrives as events, so it appears while the agent is still working.
  const liveSlug = useMemo(() => events.find((event) => event.slug && (event.event === "chart_ready" || event.event === "dashboard_ready"))?.slug, [events]);
  const slug = result?.dashboard_slug ?? liveSlug ?? knownSlug;
  const title = result?.title ?? events.findLast((event) => event.event === "dashboard_ready" || event.event === "dashboard_updated")?.title;

  // Every chart and layout change is saved as it happens, so the dashboard is redrawn after each one,
  // and once more when the run ends.
  const changes = events.filter((event) => ["chart_ready", "dashboard_ready", "dashboard_updated"].includes(event.event)).length;
  const version = changes + (running ? 0 : 1);

  const loadHistory = useCallback((thread: string) => {
    api.listRuns(thread).then((runs) => {
      setHistory([...runs].reverse());
      setRunId((current) => current ?? runs[0]?.run_id ?? null);
      if (runs.some((entry) => entry.title)) {
        api.listDashboards().then((rows) => setKnownSlug(rows.find((row) => row.thread_id === thread)?.slug ?? null)).catch(() => undefined);
      }
    }).catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!threadFromUrl) return;
    setThreadId(threadFromUrl);
    loadHistory(threadFromUrl);
  }, [threadFromUrl, loadHistory]);

  useEffect(() => { if (threadId && status && status !== "running") loadHistory(threadId); }, [status, threadId, loadHistory]);

  async function send(text: string) {
    setError(null);
    try {
      const started = await api.startRun(text, threadId);
      setThreadId(started.thread_id);
      setRunId(started.run_id);
      setPrompt("");
      setTab("progress");
      setHistory((current) => [...current, { ...started, prompt: text, status: "running", started_at: new Date().toISOString(), title: null, summary: null }]);
      router.replace(`/builder?thread=${started.thread_id}`);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "The run couldn't be started.");
    }
  }

  function startOver() {
    setThreadId(null); setRunId(null); setKnownSlug(null); setError(null); setHistory([]); setWide(false);
    router.replace("/builder");
  }

  if (!threadId) {
    return (
      <div className="h-full">
        {error && <div className="p-4"><ErrorState message={error} /></div>}
        <Welcome onSend={send} />
      </div>
    );
  }

  const tabs: [Tab, string][] = [["progress", "Progress"], ["timing", "Timing"]];

  return (
    <div className={cn("grid h-full", wide ? "grid-cols-1" : "grid-cols-[372px_minmax(0,1fr)]")}>
      <section className={cn("flex min-h-0 flex-col border-r border-border bg-card", wide && "hidden")} aria-label="Assistant">
        <header className="flex h-14 shrink-0 items-center justify-between border-b border-border px-4">
          <div className="flex gap-1" role="tablist">
            {tabs.map(([id, label]) => (
              <button key={id} role="tab" aria-selected={tab === id} onClick={() => setTab(id)}
                className={cn("rounded-md px-2.5 py-1 text-xs font-medium text-muted-foreground transition-colors hover:text-foreground", tab === id && "bg-muted text-foreground")}>
                {label}
              </button>
            ))}
          </div>
          <Button size="sm" variant="ghost" onClick={startOver}><Plus className="size-3.5" /> New</Button>
        </header>

        <div className="min-h-0 flex-1 overflow-auto p-4">
          {tab === "progress" && (
            <div className="space-y-4">
              {history.map((entry) => (
                <div key={entry.run_id} className="space-y-2">
                  <p className="ml-6 rounded-xl rounded-br-sm bg-accent px-3 py-2 text-[13px] leading-relaxed">{entry.prompt}</p>
                  {entry.run_id !== runId && entry.summary && <p className="text-[13px] leading-relaxed text-muted-foreground">{entry.summary}</p>}
                </div>
              ))}

              {error && <ErrorState message={error} />}
              {lost && running && <ErrorState message="Lost the connection to the API. Reconnecting…" />}
              {runId && <ProgressSteps milestones={milestones} />}
              {result?.error && <ErrorState message={result.error} />}
              {result?.summary && (
                <div className="space-y-2 text-[13px] leading-relaxed">
                  <p>{result.summary}</p>
                  {result.warnings?.map((warning) => <p key={warning} className="text-xs text-warning">{warning}</p>)}
                </div>
              )}

              {stages.length > 0 && (
                <details>
                  <summary className="cursor-pointer text-xs font-medium text-muted-foreground hover:text-foreground">Show every step</summary>
                  <div className="mt-2"><RunTimeline stages={stages} active={running} /></div>
                </details>
              )}
            </div>
          )}

          {tab === "timing" && (run?.timing && run.timing.turns > 0
            ? <TimingPanel timing={run.timing} wallSeconds={elapsed} />
            : <EmptyState title="Nothing to show yet">Timing appears once the agent starts.</EmptyState>)}
        </div>

        <footer className="shrink-0 border-t border-border p-3">
          <div className="flex items-end gap-2 rounded-xl border border-border bg-background p-2 focus-within:border-primary">
            <textarea value={prompt} onChange={(e) => setPrompt(e.target.value)} rows={2} aria-label="Ask for a change"
              placeholder="Ask for a change…" className="min-w-0 flex-1 resize-none bg-transparent px-1 text-[13px] leading-relaxed outline-none placeholder:text-muted-foreground"
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && prompt.trim() && !running) { e.preventDefault(); send(prompt); } }} />
            <Button size="icon" aria-label="Send" disabled={!prompt.trim() || running} onClick={() => send(prompt)}><ArrowUp className="size-4" /></Button>
          </div>
        </footer>
      </section>

      <section className="flex min-h-0 min-w-0 flex-col" aria-label="Dashboard">
        <header className="flex h-14 shrink-0 items-center gap-2.5 border-b border-border bg-card px-4">
          <h1 className="min-w-0 truncate text-sm font-semibold tracking-tight">{title ?? "New dashboard"}</h1>
          <Status status={status} hasDashboard={Boolean(slug)} warnings={result?.warnings?.length ?? 0} />
          <div className="ml-auto flex items-center gap-1">
            {slug && !running && (
              <Link href={`/dashboards/${slug}`} className="inline-flex h-8 items-center rounded-lg px-2.5 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground">Open</Link>
            )}
            <Button size="sm" variant="ghost" onClick={() => setWide(!wide)}>
              {wide ? <Minimize2 className="size-3.5" /> : <Maximize2 className="size-3.5" />} {wide ? "Show assistant" : "Full width"}
            </Button>
          </div>
        </header>

        <div className="relative min-h-0 flex-1 overflow-auto">
          {slug ? <Dashboard slug={slug} version={version} />
            : running ? <CanvasPlaceholder />
            : (
              <div className="flex h-full items-center justify-center">
                {runId && !run ? <Loading /> : <EmptyState title="No dashboard yet">{result?.error ?? "Ask for one on the left."}</EmptyState>}
              </div>
            )}
        </div>
      </section>
    </div>
  );
}
