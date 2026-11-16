"use client";

import { Plus, Table2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { Page } from "@/components/page";
import { EmptyState, ErrorState, Loading } from "@/components/states";
import { api, type WorkbookRow } from "@/lib/api";

/** Someone's workbooks: their own explorations of the semantic model, a query per tab. */
export default function WorkbooksPage() {
  const [rows, setRows] = useState<WorkbookRow[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { api.workbooks().then(setRows).catch((cause) => setError(cause.message)); }, []);
  return (
    <Page title="Workbooks" icon={<Table2 className="size-4" />} description="Explore the semantic model a query at a time. Workbooks are yours alone; add a tab to a dashboard to share it."
      actions={<Link href="/workbooks/new" className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-primary px-3.5 text-[13px] font-medium text-primary-foreground shadow-card hover:opacity-90"><Plus className="size-4" /> New workbook</Link>}>
      {error && <ErrorState message={error} />}
      {!rows && !error && <Loading />}
      {rows?.length === 0 && <EmptyState title="No workbooks yet">Start one here, or choose Explore on an answer in Analytics chat.</EmptyState>}
      {rows && rows.length > 0 && (
        <ul className="divide-y divide-border rounded-xl border border-border bg-card shadow-card">
          {rows.map((row) => (
            <li key={row.slug}>
              <Link href={`/workbooks/${row.slug}`} className="flex items-center gap-3 px-4 py-3 hover:bg-muted">
                <Table2 className="size-4 text-muted-foreground" aria-hidden />
                <span className="min-w-0 flex-1 truncate text-[13px] font-medium">{row.name}</span>
                <span className="text-xs text-muted-foreground">{row.tabs} tab{row.tabs === 1 ? "" : "s"}</span>
                <span className="w-32 text-right text-xs text-muted-foreground">{new Date(row.updated_at).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Page>
  );
}
