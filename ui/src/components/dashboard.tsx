"use client";

import { useEffect, useState } from "react";

import { ChartCard } from "@/components/charts/chart";
import { EmptyState, ErrorState, Loading } from "@/components/states";
import { api, type DashboardDetail } from "@/lib/api";
import { type ChartData, type ChartSpec, defaultRows, widths } from "@/lib/charts";
import { cn } from "@/lib/utils";

function LiveChart({ slug, chart, version, className }: { slug: string; chart: ChartSpec; version: number; className?: string }) {
  const [data, setData] = useState<ChartData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    setError(null);
    api.chartData(slug, chart.key)
      .then((result) => { if (current) setData(result); })
      .catch((cause) => { if (current) setError(cause.message); });
    return () => { current = false; };
  }, [slug, chart.key, chart.sql, version]);

  return <ChartCard spec={chart} data={data} error={error} className={className} />;
}

/** A dashboard as Nova draws it. `version` changes when the dashboard was changed, so it's reloaded and its charts refetch. */
export function Dashboard({ slug, version = 0, onLoaded, className }: { slug: string; version?: number;
  onLoaded?: (detail: DashboardDetail) => void; className?: string }) {
  const [detail, setDetail] = useState<DashboardDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    api.dashboard(slug).then((found) => { if (current) { setDetail(found); onLoaded?.(found); } })
      .catch((cause) => { if (current) setError(cause.message); });
    return () => { current = false; };
  }, [slug, version]); // eslint-disable-line react-hooks/exhaustive-deps

  if (error) return <div className="p-4"><ErrorState message={error} /></div>;
  if (!detail) return <Loading />;
  const spec = detail.spec;
  if (!spec?.charts.length) return <div className="mx-auto max-w-lg p-8"><EmptyState title="No charts yet" /></div>;
  const rows = spec.rows.length ? spec.rows : defaultRows(spec.charts);
  const byKey = new Map(spec.charts.map((chart) => [chart.key, chart]));

  return (
    <div className={cn("space-y-3 p-4", className)}>
      {rows.map((row, index) => {
        const columns = widths(row);
        return (
          <div key={index} className="grid grid-cols-1 gap-3 md:grid-cols-12">
            {row.map((slot, i) => {
              const chart = byKey.get(slot.key);
              return chart && <LiveChart key={slot.key} slug={slug} chart={chart} version={version} className={spanClass(columns[i])} />;
            })}
          </div>
        );
      })}
    </div>
  );
}

// Tailwind needs whole class names in the source to keep them.
const SPANS = ["", "md:col-span-1", "md:col-span-2", "md:col-span-3", "md:col-span-4", "md:col-span-5", "md:col-span-6",
  "md:col-span-7", "md:col-span-8", "md:col-span-9", "md:col-span-10", "md:col-span-11", "md:col-span-12"];
const spanClass = (columns: number) => SPANS[Math.max(1, Math.min(12, columns))];
