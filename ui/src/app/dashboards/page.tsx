"use client";

import { LayoutDashboard, Plus } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { Page } from "@/components/page";
import { EmptyState, ErrorState, Loading } from "@/components/states";
import { api, type DashboardRow } from "@/lib/api";

const DATE = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric" });

export default function DashboardsPage() {
  const [rows, setRows] = useState<DashboardRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { api.listDashboards().then(setRows).catch((cause) => setError(cause.message)); }, []);

  return (
    <Page title="Dashboards" icon={<LayoutDashboard className="size-4" />}
      actions={<Link href="/builder" className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-primary px-3.5 text-[13px] font-medium text-primary-foreground shadow-card hover:opacity-90"><Plus className="size-4" /> New dashboard</Link>}>
      {error && <ErrorState message={error} />}
      {!rows && !error && <Loading />}
      {rows?.length === 0 && <EmptyState title="No dashboards yet">Describe one and Nova builds it.</EmptyState>}
      {rows && rows.length > 0 && (
        <ul className="divide-y divide-border rounded-xl border border-border bg-card shadow-card">
          {rows.map((row) => (
            <li key={row.slug}>
              <Link href={`/dashboards/${row.slug}`} className="flex items-center gap-3 px-4 py-3 hover:bg-muted">
                <LayoutDashboard className="size-4 shrink-0 text-muted-foreground" aria-hidden />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-[13px] font-medium">{row.title}</span>
                  {row.summary && <span className="block truncate text-xs text-muted-foreground">{row.summary}</span>}
                </span>
                <span className="w-28 shrink-0 text-right text-xs text-muted-foreground">{DATE.format(new Date(row.updated_at))}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Page>
  );
}
