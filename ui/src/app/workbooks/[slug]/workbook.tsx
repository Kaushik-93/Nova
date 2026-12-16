"use client";

import { ArrowLeft, BarChart3, Download, LayoutDashboard, Play, Plus, Save, Sparkles, Table2, X } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { Turn } from "@/app/chat/chat-view";
import { ChartBody, Skeleton } from "@/components/charts/chart";
import { Composer } from "@/components/composer";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/field";
import { Segmented } from "@/components/ui/segmented";
import { api, downloadCsv, type ChatTurn, type Column, type DashboardRow, type QueryResult, type Workbook, type WorkbookTab } from "@/lib/api";
import { type ChartData, type ChartSpec, type Grain, KPIS, type Viz, label } from "@/lib/charts";
import { cn } from "@/lib/utils";

const PREVIEW_MS = 350;
const GRAINS: Grain[] = ["day", "week", "month", "quarter", "year"];
const VIZ_NAMES: Record<Viz, string> = {
  table: "Table", pivot: "Pivot", big_number: "Number", big_number_trend: "Number with trend", gauge: "Gauge", bullet: "Bullet",
  line: "Line", smooth_line: "Smooth line", step_line: "Step line", area: "Area", bar: "Bar", dots: "Dots", combo: "Bar and line",
  waterfall: "Waterfall", pie: "Pie", treemap: "Treemap", sunburst: "Sunburst", funnel: "Funnel", histogram: "Histogram",
  box_plot: "Box plot", scatter: "Scatter", heatmap: "Heatmap", calendar: "Calendar", radar: "Radar", sankey: "Sankey",
  network: "Network", tree: "Tree", world_map: "World map", word_cloud: "Word cloud",
};
const noop = () => undefined;
type Outcome = QueryResult | { error: string };

/** A chart key from a name: snake_case and short. */
function keyFor(name: string): string {
  const key = name.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 40);
  return /^[a-z]/.test(key) ? key : `q_${key}`.slice(0, 40).replace(/_+$/, "") || "query";
}

const blank = (name: string): ChartSpec => ({ key: keyFor(name), title: name, viz: "table", sql: "", measures: [], dimensions: [] });

/** Keeps only the chart's columns that a new result still has, and guesses them from the column types when none are left. */
function fit(chart: ChartSpec, columns: Column[]): ChartSpec {
  const names = new Set(columns.map((column) => column.name));
  const used = [...chart.measures, ...chart.dimensions, ...(chart.time_dimension ? [chart.time_dimension] : [])];
  if (used.length && used.every((name) => names.has(name))) return chart;
  const kept = { ...chart, measures: chart.measures.filter((n) => names.has(n)), dimensions: chart.dimensions.filter((n) => names.has(n)),
    time_dimension: chart.time_dimension && names.has(chart.time_dimension) ? chart.time_dimension : null };
  if (kept.measures.length || kept.dimensions.length || kept.time_dimension) return kept;
  const time = columns.find((column) => /Date/.test(column.type))?.name ?? null;
  return { ...kept, time_dimension: time, measures: columns.filter((c) => /Int|Float|Decimal/.test(c.type)).map((c) => c.name),
    dimensions: columns.filter((c) => c.name !== time && !/Int|Float|Decimal/.test(c.type)).map((c) => c.name) };
}

// --- Results and charts ---------------------------------------------------------------------------------

function ResultsTable({ result }: { result: QueryResult }) {
  return (
    <div className="flex h-full min-h-0 flex-col gap-1">
      <p className="text-xs text-muted-foreground">
        {result.row_count.toLocaleString()} row{result.row_count === 1 ? "" : "s"} in {result.elapsed_ms.toLocaleString()} ms
        {result.truncated && <span className="text-warning"> · only the first {result.rows.length.toLocaleString()} are shown</span>}
      </p>
      <div className="min-h-0 flex-1 overflow-auto rounded-xl border border-border bg-card shadow-card">
        <table className="w-full text-xs">
          <thead className="sticky top-0 bg-card">
            <tr>{result.columns.map((column) => (
              <th key={column.name} scope="col" className="border-b border-border px-2 py-1.5 text-left font-medium" title={column.type}>{column.name}</th>
            ))}</tr>
          </thead>
          <tbody>
            {result.rows.map((row, index) => (
              <tr key={index} className="border-b border-border last:border-0 hover:bg-muted/60">
                {result.columns.map((column) => <td key={column.name} className="whitespace-nowrap px-2 py-1.5 tabular-nums">{label(row[column.name])}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Preview({ chart }: { chart: ChartSpec }) {
  const [data, setData] = useState<ChartData | null>(null);
  const [error, setError] = useState<string | null>(null);
  const request = JSON.stringify(chart);
  useEffect(() => {
    let current = true;
    const timer = setTimeout(() => {
      api.chart(chart).then((result) => { if (current) { setData(result); setError(null); } })
        .catch((cause) => { if (current) { setError(cause.message); setData(null); } });
    }, PREVIEW_MS);
    return () => { current = false; clearTimeout(timer); };
  }, [request]); // eslint-disable-line react-hooks/exhaustive-deps
  const kpi = KPIS.has(chart.viz) && chart.viz !== "gauge" && chart.viz !== "bullet";
  return (
    <div className={cn("min-h-0 flex-1 rounded-xl border border-border bg-card p-4 shadow-card", kpi && "flex-none")}>
      {error ? <p className="text-xs text-destructive" role="alert">{error}</p>
        : data ? <ChartBody spec={chart} data={data} view="chart" onReady={noop} /> : <Skeleton kpi={kpi} />}
    </div>
  );
}

function Picks({ title, columns, chosen, onChange }: { title: string; columns: Column[]; chosen: string[]; onChange: (names: string[]) => void }) {
  return (
    <fieldset>
      <legend className="mb-1 text-xs font-medium">{title}</legend>
      {columns.map((column) => (
        <label key={column.name} className="flex items-center gap-2 py-0.5 text-xs">
          <input type="checkbox" className="accent-primary" checked={chosen.includes(column.name)}
            onChange={(e) => onChange(e.target.checked ? [...chosen, column.name] : chosen.filter((name) => name !== column.name))} />
          <span className="truncate font-mono text-[11px]">{column.name}</span>
        </label>
      ))}
    </fieldset>
  );
}

function ChartSettings({ chart, columns, onChange }: { chart: ChartSpec; columns: Column[]; onChange: (chart: ChartSpec) => void }) {
  return (
    <aside className="w-56 shrink-0 space-y-4 overflow-auto rounded-xl border border-border bg-card p-3 shadow-card" aria-label="Chart settings">
      <Select aria-label="Chart type" value={chart.viz} className="h-8 text-xs" onChange={(e) => onChange({ ...chart, viz: e.target.value as Viz })}>
        {Object.entries(VIZ_NAMES).map(([value, name]) => <option key={value} value={value}>{name}</option>)}
      </Select>
      <Picks title="Measures" columns={columns} chosen={chart.measures} onChange={(measures) => onChange({ ...chart, measures })} />
      <Picks title="Dimensions" columns={columns} chosen={chart.dimensions} onChange={(dimensions) => onChange({ ...chart, dimensions })} />
      <div className="space-y-1.5">
        <p className="text-xs font-medium">Time column</p>
        <Select aria-label="Time column" value={chart.time_dimension ?? ""} className="h-8 text-xs"
          onChange={(e) => onChange({ ...chart, time_dimension: e.target.value || null })}>
          <option value="">None</option>
          {columns.map((column) => <option key={column.name} value={column.name}>{column.name}</option>)}
        </Select>
        {chart.time_dimension && (
          <Select aria-label="Grain" value={chart.grain ?? ""} className="h-8 text-xs" onChange={(e) => onChange({ ...chart, grain: (e.target.value || null) as Grain | null })}>
            <option value="">Any grain</option>
            {GRAINS.map((grain) => <option key={grain} value={grain}>By {grain}</option>)}
          </Select>
        )}
      </div>
    </aside>
  );
}

// --- Ask AI: questions about the data, whose answers can replace the open tab ------------------------------

function Assistant({ chart, onUse, onClose }: { chart: ChartSpec; onUse: (chart: ChartSpec) => void; onClose: () => void }) {
  const [thread, setThread] = useState<string | null>(null);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [error, setError] = useState<string | null>(null);
  const busy = turns.some((turn) => turn.status === "running");
  const refresh = useCallback(() => {
    if (thread) api.chat(thread).then((conversation) => setTurns(conversation.turns)).catch(() => undefined);
  }, [thread]);

  async function send(prompt: string) {
    setError(null);
    try {
      const started = await api.ask(prompt, thread, chart.sql.trim() ? chart : null);
      setThread(started.thread_id);
      setTurns((current) => [...current, { run_id: started.run_id, prompt, status: "running", started_at: new Date().toISOString(), finished_at: null, result: null }]);
    } catch (cause) {
      setError((cause as Error).message);
    }
  }

  return (
    <aside className="flex w-95 shrink-0 flex-col border-l border-border bg-background" aria-label="Ask AI">
      <div className="flex h-11 items-center gap-2 border-b border-border bg-card px-3">
        <Sparkles className="size-4 text-primary" aria-hidden />
        <h2 className="text-[13px] font-semibold">Ask about this query</h2>
        <button type="button" onClick={onClose} aria-label="Close" className="ml-auto rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground"><X className="size-4" /></button>
      </div>
      <div className="flex-1 space-y-6 overflow-auto p-3">
        {turns.length === 0 && <p className="text-xs leading-relaxed text-muted-foreground">Ask a question or for a change, such as “split this by country”. Use an answer to put it in this tab.</p>}
        {turns.map((turn) => <Turn key={turn.run_id} turn={turn} onDone={refresh} onUse={onUse} />)}
        {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
      </div>
      <div className="p-3"><Composer onSend={send} disabled={busy} placeholder={busy ? "Nova is answering…" : "Ask or change the query…"} /></div>
    </aside>
  );
}

// --- Copying a tab onto a dashboard --------------------------------------------------------------------------

function AddToDashboard({ tab, disabled, onAdd }: { tab: WorkbookTab; disabled: boolean;
  onAdd: (target: { dashboard: string | null; title: string | null }) => Promise<{ dashboard: string }> }) {
  const [open, setOpen] = useState(false);
  const [dashboards, setDashboards] = useState<DashboardRow[] | null>(null);
  const [target, setTarget] = useState("");
  const [title, setTitle] = useState(tab.name);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (open && !dashboards) api.listDashboards().then(setDashboards).catch((cause) => setError(cause.message));
  }, [open, dashboards]);

  async function add() {
    setBusy(true);
    setError(null);
    try {
      setDone((await onAdd(target ? { dashboard: target, title: null } : { dashboard: null, title: title.trim() || tab.name })).dashboard);
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="relative">
      <Button variant="outline" size="sm" disabled={disabled} onClick={() => { setOpen(!open); setDone(null); }} aria-expanded={open}>
        <LayoutDashboard className="size-3.5" /> Add to dashboard
      </Button>
      {open && (
        <div className="absolute right-0 top-full z-30 mt-1 w-72 space-y-2 rounded-xl border border-border bg-card p-3 shadow-raised">
          {done ? <p className="text-xs">Added. <Link className="font-medium text-primary underline" href={`/dashboards/${done}`}>Open the dashboard</Link></p>
            : dashboards === null ? <Loading /> : (
              <>
                <Select aria-label="Dashboard" value={target} onChange={(e) => setTarget(e.target.value)} className="h-8 text-xs">
                  <option value="">A new dashboard</option>
                  {dashboards.map((row) => <option key={row.slug} value={row.slug}>{row.title}</option>)}
                </Select>
                {!target && <Input aria-label="New dashboard title" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={120} className="h-8 text-xs" />}
                <Button size="sm" className="w-full" disabled={busy} onClick={add}>{busy ? "Adding…" : "Add"}</Button>
              </>
            )}
          {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
        </div>
      )}
    </div>
  );
}

// --- The workbook ---------------------------------------------------------------------------------------------

export function WorkbookEditor({ slug }: { slug: string }) {
  const [workbook, setWorkbook] = useState<Workbook | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const [outcomes, setOutcomes] = useState<Record<string, Outcome>>({});
  const [running, setRunning] = useState(false);
  const [view, setView] = useState<"results" | "chart">("results");
  const [assistant, setAssistant] = useState(false);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saved, setSaved] = useState<Record<string, string>>({});

  useEffect(() => {
    api.workbook(slug).then((loaded) => {
      setWorkbook(loaded);
      setActive((current) => current ?? loaded.tabs[0]?.id ?? null);
      setSaved(Object.fromEntries(loaded.tabs.map((tab) => [tab.id, JSON.stringify(tab.chart)])));
    }).catch((cause) => setError(cause.message));
  }, [slug]);

  const tab = workbook?.tabs.find((item) => item.id === active) ?? null;
  const chart = tab ? tab.chart ?? blank(tab.name) : null;
  const outcome = tab ? outcomes[tab.id] : undefined;
  const result = outcome && "rows" in outcome ? outcome : null;
  const dirty = Boolean(tab && JSON.stringify(tab.chart) !== saved[tab.id]);

  const setChart = useCallback((id: string, next: ChartSpec) => {
    setWorkbook((current) => current && { ...current, tabs: current.tabs.map((item) => (item.id === id ? { ...item, chart: next } : item)) });
  }, []);

  const run = useCallback(async (id: string, next: ChartSpec) => {
    if (!next.sql.trim()) return;
    setRunning(true);
    try {
      const ran = await api.query(next.sql);
      setOutcomes((current) => ({ ...current, [id]: ran }));
      setWorkbook((current) => current && { ...current, tabs: current.tabs.map((item) => (item.id === id ? { ...item, chart: fit(item.chart ?? next, ran.columns) } : item)) });
    } catch (cause) {
      setOutcomes((current) => ({ ...current, [id]: { error: (cause as Error).message } }));
    } finally {
      setRunning(false);
    }
  }, []);

  // A tab with a query runs it when it's first opened.
  useEffect(() => {
    if (tab && chart && !outcomes[tab.id] && chart.sql.trim()) run(tab.id, chart);
  }, [tab?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  async function save() {
    if (!tab) return;
    const snapshot = tab.chart;
    try {
      await api.saveTab(slug, tab.id, snapshot?.sql.trim() ? { chart: { ...snapshot, title: tab.name } } : { clear: true });
      setSaved((current) => ({ ...current, [tab.id]: JSON.stringify(snapshot) }));
      setSaveError(null);
    } catch (cause) {
      setSaveError((cause as Error).message);
      throw cause;
    }
  }

  async function addTab() {
    const created = await api.addTab(slug).catch((cause) => { setSaveError(cause.message); return null; });
    if (!created) return;
    setSaved((current) => ({ ...current, [created.id]: JSON.stringify(created.chart) }));
    setWorkbook((current) => current && { ...current, tabs: [...current.tabs, created] });
    setActive(created.id);
    setView("results");
  }

  async function renameTab(id: string, name: string) {
    setRenaming(null);
    const trimmed = name.trim();
    if (!trimmed) return;
    const updated = await api.saveTab(slug, id, { name: trimmed }).catch((cause) => { setSaveError(cause.message); return null; });
    if (updated) setWorkbook((current) => current && { ...current, tabs: current.tabs.map((item) => (item.id === id ? { ...item, name: updated.name } : item)) });
  }

  async function removeTab(id: string) {
    if (!workbook) return;
    try {
      await api.deleteTab(slug, id);
    } catch (cause) {
      setSaveError((cause as Error).message);
      return;
    }
    const tabs = workbook.tabs.filter((item) => item.id !== id);
    setWorkbook({ ...workbook, tabs });
    setActive(tabs[0]?.id ?? null);
  }

  if (error) return <div className="m-auto w-96 p-6"><ErrorState message={error} /></div>;
  if (!workbook || !tab || !chart) return <div className="m-auto p-6"><Loading /></div>;
  const titled = { ...chart, title: tab.name };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex h-14 shrink-0 items-center gap-3 border-b border-border bg-card px-4">
        <Link href="/workbooks" aria-label="All workbooks" className="rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground"><ArrowLeft className="size-4" /></Link>
        <input defaultValue={workbook.name} aria-label="Workbook name" maxLength={120}
          onBlur={(e) => { const name = e.target.value.trim(); if (name && name !== workbook.name) api.renameWorkbook(slug, name).then(setWorkbook).catch((cause) => setSaveError(cause.message)); }}
          className="min-w-0 flex-1 truncate rounded-md bg-transparent px-1 text-[15px] font-semibold tracking-tight outline-none hover:bg-muted focus:bg-muted" />
        {saveError && <span className="max-w-72 truncate text-xs text-destructive" role="alert" title={saveError}>Not saved: {saveError}</span>}
        <AddToDashboard key={tab.id} tab={tab} disabled={!chart.sql.trim()}
          onAdd={async (target) => { if (dirty) await save(); return api.tabToDashboard(slug, tab.id, target); }} />
        <Button variant={assistant ? "default" : "outline"} size="sm" onClick={() => setAssistant(!assistant)} aria-pressed={assistant}>
          <Sparkles className="size-3.5" /> Ask AI
        </Button>
      </header>
      <div className="flex min-h-0 flex-1">
        <section className="flex min-w-0 flex-1 flex-col gap-3 p-4" aria-label="Query">
          <textarea value={chart.sql} onChange={(e) => setChart(tab.id, { ...chart, sql: e.target.value })} aria-label="SQL" spellCheck={false} rows={8}
            placeholder="SELECT … FROM …   (Ctrl+Enter runs it)"
            onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); run(tab.id, chart); } }}
            className="w-full shrink-0 resize-y rounded-xl border border-border bg-card p-3 font-mono text-xs leading-relaxed shadow-card outline-none focus:border-primary" />
          <div className="flex flex-wrap items-center gap-2">
            <Button size="sm" onClick={() => run(tab.id, chart)} disabled={running || !chart.sql.trim()}><Play className="size-3.5" /> {running ? "Running…" : "Run"}</Button>
            <Segmented label="View" value={view} onChange={setView}
              options={[{ value: "results", label: "Results", icon: <Table2 className="size-3.5" aria-hidden /> },
                { value: "chart", label: "Chart", icon: <BarChart3 className="size-3.5" aria-hidden /> }]} />
            <span className="ml-auto flex items-center gap-1">
              <Button variant="ghost" size="sm" disabled={!result}
                onClick={() => downloadCsv(chart.sql, `${chart.key}.csv`).catch((cause) => setSaveError(cause.message))}><Download className="size-3.5" /> CSV</Button>
              <Button variant="outline" size="sm" disabled={!dirty} onClick={() => save().catch(noop)}><Save className="size-3.5" /> {dirty ? "Save" : "Saved"}</Button>
            </span>
          </div>
          <div className="flex min-h-0 flex-1 gap-3">
            {outcome && "error" in outcome ? <div className="flex-1"><ErrorState message={outcome.error} /></div>
              : !result ? <p className="m-auto text-sm text-muted-foreground">{running ? "Running…" : "Write a query and run it."}</p>
              : view === "results" ? <div className="min-w-0 flex-1"><ResultsTable result={result} /></div>
              : (
                <>
                  <ChartSettings chart={chart} columns={result.columns} onChange={(next) => setChart(tab.id, next)} />
                  <div className="flex min-w-0 flex-1 flex-col"><Preview chart={titled} /></div>
                </>
              )}
          </div>
        </section>
        {assistant && <Assistant chart={titled} onClose={() => setAssistant(false)}
          onUse={(next) => { const used = { ...next, key: chart.key, title: tab.name }; setChart(tab.id, used); run(tab.id, used); setView("chart"); }} />}
      </div>
      <nav className="flex h-10 shrink-0 items-center gap-1 overflow-x-auto border-t border-border bg-card px-2" aria-label="Tabs">
        {workbook.tabs.map((item) => (
          <div key={item.id} className={cn("group flex h-8 shrink-0 items-center rounded-md text-xs", item.id === active ? "bg-accent text-primary" : "text-muted-foreground hover:bg-muted")}>
            {renaming === item.id ? (
              <input autoFocus defaultValue={item.name} aria-label="Tab name" maxLength={80} className="h-7 w-36 rounded bg-card px-2 text-foreground outline-none"
                onBlur={(e) => renameTab(item.id, e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); if (e.key === "Escape") setRenaming(null); }} />
            ) : (
              <button type="button" onClick={() => setActive(item.id)} onDoubleClick={() => setRenaming(item.id)}
                aria-current={item.id === active ? "page" : undefined} title="Double-click to rename" className="h-full max-w-48 truncate px-3 font-medium">
                {item.name}
              </button>
            )}
            {workbook.tabs.length > 1 && item.id === active && renaming !== item.id && (
              <button type="button" aria-label={`Delete ${item.name}`} onClick={() => removeTab(item.id)} className="mr-1 rounded p-0.5 opacity-60 hover:bg-card hover:opacity-100">
                <X className="size-3" />
              </button>
            )}
          </div>
        ))}
        <button type="button" onClick={addTab} aria-label="New tab" className="flex size-8 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground">
          <Plus className="size-4" />
        </button>
      </nav>
    </div>
  );
}
