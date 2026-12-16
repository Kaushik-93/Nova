"use client";

import { ArrowLeft, MessageSquare, Pencil, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { use, useState, type FormEvent } from "react";

import { Dashboard } from "@/components/dashboard";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { ConfirmButton } from "@/components/ui/confirm-button";
import { Input } from "@/components/ui/field";
import { api, type DashboardDetail } from "@/lib/api";

export default function DashboardPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = use(params);
  const router = useRouter();
  const [detail, setDetail] = useState<DashboardDetail | null>(null);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function rename(event: FormEvent) {
    event.preventDefault();
    if (!renaming?.trim()) return;
    try {
      setDetail(await api.renameDashboard(slug, renaming.trim()));
      setRenaming(null);
    } catch (cause) {
      setError((cause as Error).message);
    }
  }

  async function remove() {
    try {
      await api.deleteDashboard(slug);
      router.push("/dashboards");
    } catch (cause) {
      setError((cause as Error).message);
    }
  }

  return (
    <div className="flex h-full flex-col">
      <header className="flex min-h-14 shrink-0 items-center gap-2 border-b border-border bg-card px-4 py-2 sm:px-6">
        <Link href="/dashboards" aria-label="All dashboards" className="text-muted-foreground hover:text-foreground"><ArrowLeft className="size-4" /></Link>
        {renaming !== null ? (
          <form onSubmit={rename} className="flex items-center gap-1.5">
            <Input aria-label="Dashboard title" autoFocus maxLength={120} className="h-8 w-64 text-xs" value={renaming} onChange={(e) => setRenaming(e.target.value)} />
            <Button type="submit" size="sm">Save</Button>
            <Button type="button" variant="ghost" size="sm" onClick={() => setRenaming(null)}>Cancel</Button>
          </form>
        ) : (
          <div className="min-w-0">
            <h1 className="truncate text-[15px] font-semibold tracking-tight">{detail?.title ?? "Dashboard"}</h1>
            {detail?.summary && <p className="truncate text-xs text-muted-foreground">{detail.summary}</p>}
          </div>
        )}
        {detail && (
          <div className="ml-auto flex items-center gap-1">
            <Link href={`/builder?thread=${detail.thread_id}`} className="inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground">
              <MessageSquare className="size-3.5" /> Change with Nova
            </Link>
            {renaming === null && <Button variant="ghost" size="sm" onClick={() => setRenaming(detail.title)}><Pencil className="size-3.5" /> Rename</Button>}
            <ConfirmButton confirm="Delete this dashboard?" onConfirm={remove}><Trash2 className="size-3.5" /> Delete</ConfirmButton>
          </div>
        )}
      </header>
      {error && <div className="p-3"><ErrorState message={error} /></div>}
      <div className="min-h-0 flex-1 overflow-auto"><Dashboard slug={slug} onLoaded={setDetail} /></div>
    </div>
  );
}
