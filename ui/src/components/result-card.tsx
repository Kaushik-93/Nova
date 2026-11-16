"use client";

import { BarChart3, Code2, Compass, CornerDownLeft, Database, Download, Table2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { ChartBody, Skeleton } from "@/components/charts/chart";
import { Certified } from "@/components/semantic";
import { Button } from "@/components/ui/button";
import { Segmented } from "@/components/ui/segmented";
import { api, downloadCsv, type ChartResult } from "@/lib/api";
import { type ChartSpec, KPIS, formatWindow } from "@/lib/charts";
import { cn } from "@/lib/utils";

const noop = () => undefined;
const TABULAR = new Set(["table", "pivot"]);

/** A chart spec, written into a link: Explore opens it in a workbook. */
export function exploreHref(chart: ChartSpec): string {
  const bytes = new TextEncoder().encode(JSON.stringify(chart));
  const encoded = btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  return `/workbooks/new?chart=${encoded}`;
}

/** An answer from the semantic layer: where it came from, whether a person has reviewed every
 *  definition behind it, the numbers as results or a chart, and the SQL Cube ran for them. The
 *  numbers are fetched here, as the person looking, so an answer never shows them more than their
 *  own query would. */
export function ResultCard({ chart, explanation, className, onUse }: { chart: ChartSpec; explanation?: string; className?: string;
  onUse?: (chart: ChartSpec) => void }) {
  const [data, setData] = useState<ChartResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<"chart" | "table">(TABULAR.has(chart.viz) ? "table" : "chart");
  const [sql, setSql] = useState<string | null>(null);
  const [showSql, setShowSql] = useState(false);
  const [exporting, setExporting] = useState(false);
  const request = JSON.stringify(chart);

  useEffect(() => {
    let current = true;
    setData(null);
    setError(null);
    api.semanticChart(chart).then((result) => { if (current) setData(result); })
      .catch((cause) => { if (current) setError(cause.message); });
    return () => { current = false; };
  }, [request]); // eslint-disable-line react-hooks/exhaustive-deps

  async function toggleSql() {
    setShowSql(!showSql);
    if (sql === null && data) {
      try {
        setSql((await api.semanticSql(data.query)).sql);
      } catch (cause) {
        setSql(`-- ${(cause as Error).message}`);
      }
    }
  }

  async function exportCsv() {
    if (!data) return;
    setExporting(true);
    try {
      await downloadCsv(data.query, `${chart.key}.csv`);
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setExporting(false);
    }
  }

  const kpi = KPIS.has(chart.viz) && chart.viz !== "gauge" && chart.viz !== "bullet";
  const switchable = !kpi && !TABULAR.has(chart.viz) && data && data.rows.length > 0;
  return (
    <article className={cn("overflow-hidden rounded-xl border border-border bg-card shadow-card", className)} aria-label={chart.title}>
      <header className="flex items-center gap-3 border-b border-border px-4 py-2">
        <span className="inline-flex items-center gap-1.5 text-xs text-muted-foreground"><Database className="size-3.5" aria-hidden /> Queried semantic model</span>
        {data && <Certified certified={data.certified} />}
        {switchable && (
          <Segmented label={`${chart.title}: view`} value={view} onChange={setView} className="ml-auto"
            options={[{ value: "table", label: "Results", icon: <Table2 className="size-3.5" aria-hidden /> },
              { value: "chart", label: "Chart", icon: <BarChart3 className="size-3.5" aria-hidden /> }]} />
        )}
      </header>
      <div className="px-4 pt-3">
        <h3 className="text-[13px] font-semibold">{chart.title}</h3>
        {data?.window && <p className="text-[11px] text-muted-foreground">{formatWindow(data.window)}</p>}
        <div className={cn("mt-2", kpi ? "min-h-12" : "h-72")}>
          {error ? <p className="text-xs text-destructive" role="alert">{error}</p>
            : data ? <ChartBody spec={chart} data={data} view={view} onReady={noop} />
            : <Skeleton kpi={kpi} />}
        </div>
        {data?.truncated && <p className="mt-1 text-[11px] text-warning">Showing the first {chart.limit} rows only.</p>}
        {explanation && <p className="mt-2 text-xs leading-relaxed text-muted-foreground">{explanation}</p>}
      </div>
      <footer className="mt-3 flex flex-wrap items-center gap-1 border-t border-border px-2 py-1.5">
        {onUse && <Button size="sm" onClick={() => onUse(chart)}><CornerDownLeft className="size-3.5" /> Use in this tab</Button>}
        <Button variant="ghost" size="sm" onClick={toggleSql} disabled={!data} aria-expanded={showSql}><Code2 className="size-3.5" /> SQL</Button>
        {!onUse && <Link href={exploreHref(chart)} className="inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground">
          <Compass className="size-3.5" /> Explore
        </Link>}
        <Button variant="ghost" size="sm" onClick={exportCsv} disabled={!data || exporting}><Download className="size-3.5" /> {exporting ? "Exporting…" : "Download CSV"}</Button>
      </footer>
      {showSql && (
        <pre className="max-h-64 overflow-auto border-t border-border bg-muted px-4 py-3 font-mono text-[11px] leading-relaxed">{sql ?? "Loading…"}</pre>
      )}
    </article>
  );
}
