"use client";

import { ArrowLeft, BarChart3, ChevronDown, ChevronRight, Code2, LayoutDashboard, Plus, Search, Sparkles, Table2, X } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { Turn } from "@/app/chat/chat-view";
import { ChartBody, Skeleton } from "@/components/charts/chart";
import { Composer } from "@/components/composer";
import { Certified, MemberIcon, memberTint, kindOf } from "@/components/semantic";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/field";
import { Segmented } from "@/components/ui/segmented";
import { api, downloadCsv, type ChartResult, type ChatTurn, type Project, type QueryFilter, type SemanticMember,
  type SemanticSource, type Workbook, type WorkbookTab } from "@/lib/api";
import { type ChartSpec, KPIS } from "@/lib/charts";
import { GRAINS, OPERATORS, PERIODS, VIZ_CHOICES, asResults, autoViz, emptyChart, filtersOf, hasMembers, keyFor, toggle,
  windowLabel, withFilters, withViz, type Grain } from "@/lib/query-builder";
import { cn } from "@/lib/utils";

type Member = SemanticMember & { cube: string; source: string };
const SAVE_MS = 700;
const RUN_MS = 350;

// --- The members someone can query, by cube -----------------------------------------------------------

function MemberPanel({ meta, chart, onToggle }: { meta: SemanticSource[]; chart: ChartSpec; onToggle: (member: SemanticMember) => void }) {
  const [source, setSource] = useState(meta[0]?.source ?? "");
  const [search, setSearch] = useState("");
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const chosen = new Set([...chart.measures, ...chart.dimensions, ...(chart.time_dimension ? [chart.time_dimension] : [])]);
  // A tab already using a source opens on it.
  useEffect(() => {
    const used = meta.find((item) => item.cubes.some((cube) => [...chosen].some((name) => name.startsWith(`${cube.name}.`))));
    if (used) setSource(used.source);
  }, [meta]); // eslint-disable-line react-hooks/exhaustive-deps
  const needle = search.trim().toLowerCase();
  const cubes = meta.find((item) => item.source === source)?.cubes ?? [];

  return (
    <aside className="flex w-72 shrink-0 flex-col border-r border-border bg-card" aria-label="Members">
      <div className="space-y-2 border-b border-border p-3">
        <Select aria-label="Source" value={source} onChange={(e) => setSource(e.target.value)} className="h-8 text-xs">
          {meta.map((item) => <option key={item.source} value={item.source}>{item.display_name}</option>)}
        </Select>
        <label className="flex h-8 items-center gap-2 rounded-lg border border-border bg-background px-2.5 text-xs focus-within:border-primary">
          <Search className="size-3.5 text-muted-foreground" aria-hidden />
          <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search members" aria-label="Search members"
            className="w-full bg-transparent outline-none placeholder:text-muted-foreground" />
        </label>
      </div>
      <div className="flex-1 overflow-auto p-2">
        {cubes.map((cube) => {
          const members = [...cube.measures, ...cube.dimensions].filter((m) => !needle || m.title.toLowerCase().includes(needle)
            || m.short_name.toLowerCase().includes(needle));
          if (needle && members.length === 0) return null;
          const open = needle || !closed.has(cube.name);
          return (
            <div key={cube.name} className="mb-1">
              <button type="button" aria-expanded={Boolean(open)} onClick={() => setClosed((current) => {
                const next = new Set(current);
                if (next.has(cube.name)) next.delete(cube.name); else next.add(cube.name);
                return next;
              })} className="flex w-full items-center gap-1.5 rounded-md px-1.5 py-1 text-left text-xs font-semibold hover:bg-muted">
                {open ? <ChevronDown className="size-3.5 text-muted-foreground" /> : <ChevronRight className="size-3.5 text-muted-foreground" />}
                <span className="truncate">{cube.title}</span>
              </button>
              {open && (
                <ul className="ml-2 border-l border-border pl-1.5">
                  {members.map((member) => {
                    const kind = kindOf(member);
                    const selected = chosen.has(member.name);
                    return (
                      <li key={member.name}>
                        <button type="button" onClick={() => onToggle(member)} aria-pressed={selected}
                          title={member.description ?? member.title}
                          className={cn("flex w-full items-center gap-2 rounded-md px-1.5 py-1 text-left text-xs hover:bg-muted",
                            selected && memberTint(kind))}>
                          <MemberIcon type={member.type} kind={kind} className={selected ? "" : "text-muted-foreground"} />
                          <span className="truncate">{member.title}</span>
                          {member.status === "reviewed" && <span className="ml-auto text-[10px] text-success" title="Reviewed by a person">✓</span>}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          );
        })}
        {cubes.length === 0 && <p className="p-2 text-xs text-muted-foreground">This source has no semantic model yet.</p>}
      </div>
    </aside>
  );
}

// --- What's asked: members, time and filters -----------------------------------------------------------

function Chip({ member, label, onRemove, children }: { member?: Member; label: string; onRemove: () => void; children?: React.ReactNode }) {
  const kind = member ? kindOf(member) : "dimension";
  return (
    <span className={cn("inline-flex h-7 items-center gap-1.5 rounded-md pl-2 text-xs font-medium", memberTint(kind))}>
      <MemberIcon type={member?.type ?? "string"} kind={kind} />
      <span className="max-w-48 truncate">{label}</span>
      {children}
      <button type="button" onClick={onRemove} aria-label={`Remove ${label}`} className="flex h-full items-center rounded-r-md px-1.5 opacity-70 hover:opacity-100">
        <X className="size-3" />
      </button>
    </span>
  );
}

function QueryBar({ chart, members, onChange }: { chart: ChartSpec; members: Map<string, Member>; onChange: (chart: ChartSpec) => void }) {
  const title = (name: string) => members.get(name)?.title ?? name.split(".").pop() ?? name;
  const remove = (list: "measures" | "dimensions", name: string) => onChange({ ...chart, [list]: chart[list].filter((n) => n !== name) });
  const time = chart.time_dimension;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {chart.measures.map((name) => <Chip key={name} member={members.get(name)} label={title(name)} onRemove={() => remove("measures", name)} />)}
      {chart.dimensions.map((name) => <Chip key={name} member={members.get(name)} label={title(name)} onRemove={() => remove("dimensions", name)} />)}
      {time && (
        <Chip member={members.get(time)} label={title(time)} onRemove={() => onChange({ ...chart, time_dimension: null, grain: null, periods: null, time_axis: null })}>
          <select aria-label="Group by" value={chart.grain ?? "month"} onChange={(e) => onChange({ ...chart, grain: e.target.value as Grain })}
            className="h-5 rounded bg-card/70 px-1 text-[11px] outline-none">
            {GRAINS.map((grain) => <option key={grain} value={grain}>by {grain}</option>)}
          </select>
          <select aria-label="Window" value={chart.periods ?? ""} onChange={(e) => onChange({ ...chart, periods: e.target.value ? Number(e.target.value) : null })}
            className="h-5 rounded bg-card/70 px-1 text-[11px] outline-none">
            {PERIODS.map((periods) => (
              <option key={periods ?? "all"} value={periods ?? ""}>{periods ? `last ${periods} ${chart.grain ?? "month"}${periods === 1 ? "" : "s"}` : "all time"}</option>
            ))}
          </select>
        </Chip>
      )}
      {!hasMembers(chart) && <span className="text-xs text-muted-foreground">Choose measures and dimensions on the left.</span>}
    </div>
  );
}

function FilterBar({ chart, members, onChange }: { chart: ChartSpec; members: Map<string, Member>; onChange: (chart: ChartSpec) => void }) {
  const filters = filtersOf(chart);
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState<{ member: string; operator: string; values: string }>({ member: "", operator: "equals", values: "" });
  const dimensions = [...members.values()].filter((m) => kindOf(m) === "dimension" && chart.measures.concat(chart.dimensions)
    .some((name) => name.split(".")[0] === m.cube) || chart.dimensions.includes(m.name));
  const choices = dimensions.length ? dimensions : [...members.values()].filter((m) => kindOf(m) === "dimension");
  const operator = OPERATORS.find((o) => o.value === draft.operator)!;
  const add = () => {
    const values = draft.values.split(",").map((v) => v.trim()).filter(Boolean);
    if (!draft.member || (operator.needsValues && !values.length)) return;
    onChange(withFilters(chart, [...filters, { member: draft.member, operator: draft.operator, values: operator.needsValues ? values : [] }]));
    setAdding(false);
    setDraft({ member: "", operator: "equals", values: "" });
  };
  return (
    <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filters">
      {filters.map((filter: QueryFilter, index) => (
        <span key={index} className="inline-flex h-7 items-center overflow-hidden rounded-md border border-border bg-card text-xs">
          <span className="px-2 font-medium">{members.get(filter.member)?.title ?? filter.member}</span>
          <span className="border-l border-border px-2 text-muted-foreground">{OPERATORS.find((o) => o.value === filter.operator)?.label ?? filter.operator}</span>
          {filter.values.length > 0 && <span className="max-w-48 truncate border-l border-border px-2">{filter.values.join(", ")}</span>}
          <button type="button" aria-label="Remove filter" onClick={() => onChange(withFilters(chart, filters.filter((_, i) => i !== index)))}
            className="flex h-full items-center border-l border-border px-1.5 text-muted-foreground hover:bg-muted hover:text-foreground">
            <X className="size-3" />
          </button>
        </span>
      ))}
      {adding ? (
        <span className="inline-flex flex-wrap items-center gap-1 rounded-md border border-primary/50 bg-card p-1 text-xs">
          <select aria-label="Filter on" value={draft.member} onChange={(e) => setDraft({ ...draft, member: e.target.value })} className="h-6 rounded bg-muted px-1 outline-none">
            <option value="">Choose a dimension</option>
            {choices.map((m) => <option key={m.name} value={m.name}>{m.title}</option>)}
          </select>
          <select aria-label="Operator" value={draft.operator} onChange={(e) => setDraft({ ...draft, operator: e.target.value })} className="h-6 rounded bg-muted px-1 outline-none">
            {OPERATORS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
          {operator.needsValues && (
            <input value={draft.values} onChange={(e) => setDraft({ ...draft, values: e.target.value })} placeholder="Values, comma-separated" aria-label="Values"
              onKeyDown={(e) => { if (e.key === "Enter") add(); }} className="h-6 w-44 rounded bg-muted px-1.5 outline-none" />
          )}
          <Button size="sm" className="h-6 px-2" onClick={add}>Add</Button>
          <button type="button" aria-label="Cancel" onClick={() => setAdding(false)} className="px-1 text-muted-foreground hover:text-foreground"><X className="size-3" /></button>
        </span>
      ) : (
        <button type="button" onClick={() => setAdding(true)} disabled={!hasMembers(chart)}
          className="inline-flex h-7 items-center gap-1 rounded-md border border-dashed border-border px-2 text-xs text-muted-foreground hover:border-primary hover:text-foreground disabled:opacity-40">
          <Plus className="size-3" /> Filter
        </button>
      )}
    </div>
  );
}

// --- The answer: results or a chart, and the SQL behind it ------------------------------------------------

function Results({ chart, view }: { chart: ChartSpec; view: "table" | "chart" }) {
  const [data, setData] = useState<ChartResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sql, setSql] = useState<string | null>(null);
  const [showSql, setShowSql] = useState(false);
  const shown = view === "table" ? asResults(chart) : chart;
  const request = JSON.stringify(shown);

  useEffect(() => {
    setSql(null);
    if (!hasMembers(chart)) { setData(null); setError(null); return; }
    let current = true;
    const timer = setTimeout(() => {
      api.semanticChart(shown).then((result) => { if (current) { setData(result); setError(null); } })
        .catch((cause) => { if (current) { setError(cause.message); setData(null); } });
    }, RUN_MS);
    return () => { current = false; clearTimeout(timer); };
  }, [request]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!showSql || sql !== null || !data) return;
    api.semanticSql(data.query).then((result) => setSql(result.sql)).catch((cause) => setSql(`-- ${cause.message}`));
  }, [showSql, sql, data]);

  if (!hasMembers(chart)) {
    return <div className="flex h-full items-center justify-center text-sm text-muted-foreground">Pick a measure to see numbers.</div>;
  }
  const kpi = KPIS.has(shown.viz) && shown.viz !== "gauge" && shown.viz !== "bullet";
  return (
    <div className="flex h-full min-h-0 flex-col gap-2">
      <div className="flex items-center gap-3 text-xs text-muted-foreground">
        {data && <Certified certified={data.certified} />}
        {data && <span>{data.row_count.toLocaleString()} row{data.row_count === 1 ? "" : "s"}{data.truncated ? " (limit reached)" : ""}</span>}
        <span className="ml-auto flex items-center gap-1">
          <Button variant="ghost" size="sm" onClick={() => setShowSql(!showSql)} aria-expanded={showSql} disabled={!data}><Code2 className="size-3.5" /> Generated SQL</Button>
          <Button variant="ghost" size="sm" disabled={!data} onClick={() => data && downloadCsv(data.query, `${chart.key}.csv`).catch((cause) => setError(cause.message))}>CSV</Button>
        </span>
      </div>
      {showSql && <pre className="max-h-48 shrink-0 overflow-auto rounded-lg border border-border bg-muted p-3 font-mono text-[11px] leading-relaxed" aria-label="Generated SQL, read only">{sql ?? "Loading…"}</pre>}
      <div className={cn("min-h-0 flex-1 rounded-xl border border-border bg-card p-4 shadow-card", kpi && "flex-none")}>
        {error ? <p className="text-xs text-destructive" role="alert">{error}</p>
          : data ? <ChartBody spec={shown} data={data} view={view === "table" ? "table" : "chart"} onReady={noop} />
          : <Skeleton kpi={kpi} />}
      </div>
    </div>
  );
}

const noop = () => undefined;

// --- The workbook's assistant: asks about the data, and can rewrite the open tab -----------------------------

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
      const started = await api.ask(prompt, thread, hasMembers(chart) ? chart : null);
      setThread(started.thread_id);
      setTurns((current) => [...current, { run_id: started.run_id, prompt, status: "running", started_at: new Date().toISOString(), finished_at: null, result: null }]);
    } catch (cause) {
      setError((cause as Error).message);
    }
  }

  return (
    <aside className="flex w-[380px] shrink-0 flex-col border-l border-border bg-background" aria-label="Workbook assistant">
      <div className="flex h-11 items-center gap-2 border-b border-border bg-card px-3">
        <Sparkles className="size-4 text-primary" aria-hidden />
        <h2 className="text-[13px] font-semibold">Ask about this query</h2>
        <button type="button" onClick={onClose} aria-label="Close the assistant" className="ml-auto rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground"><X className="size-4" /></button>
      </div>
      <div className="flex-1 space-y-6 overflow-auto p-3">
        {turns.length === 0 && <p className="text-xs leading-relaxed text-muted-foreground">Ask a question, or ask for a change, such as “split this by country” or “only the last 6 months”. Use an answer to put it in this tab.</p>}
        {turns.map((turn) => <Turn key={turn.run_id} turn={turn} onDone={refresh} onUse={onUse} />)}
        {error && <p className="text-xs text-destructive" role="alert">{error}</p>}
      </div>
      <div className="p-3"><Composer onSend={send} disabled={busy} placeholder={busy ? "Nova is answering…" : "Ask or change the query…"} /></div>
    </aside>
  );
}

// --- Copying a tab onto a dashboard ---------------------------------------------------------------------------

function AddToDashboard({ slug, tab, disabled }: { slug: string; tab: WorkbookTab; disabled: boolean }) {
  const [open, setOpen] = useState(false);
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [project, setProject] = useState("");
  const [sheet, setSheet] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState<{ project: string; sheet: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!open || projects) return;
    api.projects().then((rows) => { const editable = rows.filter((row) => row.can_edit); setProjects(editable); setProject(editable[0]?.slug ?? ""); })
      .catch((cause) => setError(cause.message));
  }, [open, projects]);
  const sheets = projects?.find((row) => row.slug === project)?.sheets ?? [];

  async function add() {
    setBusy(true);
    setError(null);
    try {
      setDone(await api.tabToDashboard(slug, tab.id, { project, sheet: sheet || null, sheet_name: sheet ? null : tab.name }));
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
          {done ? (
            <p className="text-xs">Added. <Link className="font-medium text-primary underline" href={`/projects/${done.project}?sheet=${done.sheet}`}>Open the sheet</Link></p>
          ) : projects === null ? <Loading /> : projects.length === 0 ? (
            <p className="text-xs text-muted-foreground">You have no projects you can change. Build a dashboard first, or ask an administrator.</p>
          ) : (
            <>
              <Select aria-label="Project" value={project} onChange={(e) => { setProject(e.target.value); setSheet(""); }} className="h-8 text-xs">
                {projects.map((row) => <option key={row.slug} value={row.slug}>{row.name}</option>)}
              </Select>
              <Select aria-label="Sheet" value={sheet} onChange={(e) => setSheet(e.target.value)} className="h-8 text-xs">
                <option value="">A new sheet, “{tab.name}”</option>
                {sheets.map((row) => <option key={row.slug} value={row.slug}>{row.name}</option>)}
              </Select>
              <Button size="sm" className="w-full" disabled={busy || !project} onClick={add}>{busy ? "Adding…" : "Add"}</Button>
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
  const [meta, setMeta] = useState<SemanticSource[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const [view, setView] = useState<"table" | "chart">("table");
  const [pinnedViz, setPinnedViz] = useState(false);
  const [assistant, setAssistant] = useState(false);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const saved = useRef<Record<string, string>>({});

  useEffect(() => {
    api.workbook(slug).then((loaded) => {
      setWorkbook(loaded);
      setActive((current) => current ?? loaded.tabs[0]?.id ?? null);
      for (const tab of loaded.tabs) saved.current[tab.id] = JSON.stringify(tab.chart);
    }).catch((cause) => setError(cause.message));
    api.semanticMeta().then(setMeta).catch((cause) => setError(cause.message));
  }, [slug]);

  const members = useMemo(() => {
    const found = new Map<string, Member>();
    for (const source of meta ?? []) for (const cube of source.cubes) {
      for (const member of [...cube.measures, ...cube.dimensions]) found.set(member.name, { ...member, cube: cube.name, source: source.source });
    }
    return found;
  }, [meta]);

  const tab = workbook?.tabs.find((item) => item.id === active) ?? null;
  const chart = tab?.chart ?? (tab ? emptyChart(tab.name) : null);

  const setChart = useCallback((next: ChartSpec, options: { viz?: boolean } = {}) => {
    if (!tab) return;
    const fitted = options.viz || pinnedViz ? next : withViz(next, autoViz(next));
    const titled = { ...fitted, title: tab.name, key: fitted.key || keyFor(tab.name) };
    setWorkbook((current) => current && { ...current, tabs: current.tabs.map((item) => (item.id === tab.id ? { ...item, chart: titled } : item)) });
  }, [tab, pinnedViz]);

  // Each tab saves itself shortly after it changes.
  const pending = tab ? JSON.stringify(tab.chart) : null;
  useEffect(() => {
    if (!tab || pending === saved.current[tab.id]) return;
    const timer = setTimeout(() => {
      const empty = !tab.chart || !hasMembers(tab.chart);
      api.saveTab(slug, tab.id, empty ? { clear: true } : { chart: tab.chart })
        .then(() => { saved.current[tab.id] = pending ?? "null"; setSaveError(null); })
        .catch((cause) => setSaveError(cause.message));
    }, SAVE_MS);
    return () => clearTimeout(timer);
  }, [slug, tab, pending]);

  async function addTab() {
    const created = await api.addTab(slug);
    saved.current[created.id] = "null";
    setWorkbook((current) => current && { ...current, tabs: [...current.tabs, created] });
    setActive(created.id);
    setPinnedViz(false);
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
  if (!workbook || !meta || !tab || !chart) return <div className="m-auto p-6"><Loading /></div>;
  const fixedView = chart.viz === "table" || chart.viz === "pivot";

  return (
    <div className="flex h-full min-h-0 flex-col">
      <header className="flex h-14 shrink-0 items-center gap-3 border-b border-border bg-card px-4">
        <Link href="/workbooks" aria-label="All workbooks" className="rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground"><ArrowLeft className="size-4" /></Link>
        <input defaultValue={workbook.name} aria-label="Workbook name" maxLength={120}
          onBlur={(e) => { const name = e.target.value.trim(); if (name && name !== workbook.name) api.renameWorkbook(slug, name).then(setWorkbook).catch((cause) => setSaveError(cause.message)); }}
          className="min-w-0 flex-1 truncate rounded-md bg-transparent px-1 text-[15px] font-semibold tracking-tight outline-none hover:bg-muted focus:bg-muted" />
        {saveError && <span className="max-w-72 truncate text-xs text-destructive" role="alert" title={saveError}>Not saved: {saveError}</span>}
        <AddToDashboard slug={slug} tab={tab} disabled={!tab.chart || !hasMembers(tab.chart)} />
        <Button variant={assistant ? "default" : "outline"} size="sm" onClick={() => setAssistant(!assistant)} aria-pressed={assistant}>
          <Sparkles className="size-3.5" /> Ask AI
        </Button>
      </header>
      <div className="flex min-h-0 flex-1">
        <MemberPanel meta={meta} chart={chart} onToggle={(member) => setChart(toggle(chart, member))} />
        <section className="flex min-w-0 flex-1 flex-col gap-3 p-4" aria-label="Query">
          <QueryBar chart={chart} members={members} onChange={(next) => setChart(next)} />
          <FilterBar chart={chart} members={members} onChange={(next) => setChart(next)} />
          <div className="flex flex-wrap items-center gap-2">
            {!fixedView && (
              <Segmented label="View" value={view} onChange={setView}
                options={[{ value: "table", label: "Results", icon: <Table2 className="size-3.5" aria-hidden /> },
                  { value: "chart", label: "Chart", icon: <BarChart3 className="size-3.5" aria-hidden /> }]} />
            )}
            <Select aria-label="Chart type" value={chart.viz} className="h-8 w-40 text-xs"
              onChange={(e) => { setPinnedViz(true); setChart(withViz(chart, e.target.value as ChartSpec["viz"]), { viz: true }); setView("chart"); }}>
              {VIZ_CHOICES.map((choice) => <option key={choice.value} value={choice.value}>{choice.label}</option>)}
              {!VIZ_CHOICES.some((choice) => choice.value === chart.viz) && <option value={chart.viz}>{chart.viz}</option>}
            </Select>
            {chart.time_dimension && <span className="text-xs text-muted-foreground">{windowLabel(chart)}</span>}
          </div>
          <div className="min-h-0 flex-1"><Results chart={chart} view={fixedView ? "table" : view} /></div>
        </section>
        {assistant && <Assistant chart={chart} onClose={() => setAssistant(false)}
          onUse={(next) => { setPinnedViz(true); setChart({ ...next, key: chart.key }, { viz: true }); setView("chart"); }} />}
      </div>
      <nav className="flex h-10 shrink-0 items-center gap-1 overflow-x-auto border-t border-border bg-card px-2" aria-label="Tabs">
        {workbook.tabs.map((item) => (
          <div key={item.id} className={cn("group flex h-8 shrink-0 items-center rounded-md text-xs", item.id === active ? "bg-accent text-primary" : "text-muted-foreground hover:bg-muted")}>
            {renaming === item.id ? (
              <input autoFocus defaultValue={item.name} aria-label="Tab name" maxLength={80} className="h-7 w-36 rounded bg-card px-2 text-foreground outline-none"
                onBlur={(e) => renameTab(item.id, e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); if (e.key === "Escape") setRenaming(null); }} />
            ) : (
              <button type="button" onClick={() => { setActive(item.id); setPinnedViz(Boolean(item.chart)); }} onDoubleClick={() => setRenaming(item.id)}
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
