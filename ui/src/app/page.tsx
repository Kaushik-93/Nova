"use client";

import { ArrowRight, LayoutDashboard, Library, MessageSquare } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { Composer } from "@/components/composer";
import { Loading } from "@/components/states";
import { api, type ChatSummary, type DashboardRow } from "@/lib/api";
import { useAuth } from "@/lib/auth";

function Recent({ title, empty, items }: { title: string; empty: string; items: { href: string; label: string; icon: typeof MessageSquare }[] }) {
  return (
    <section>
      <h2 className="mb-2 text-xs font-medium text-muted-foreground">{title}</h2>
      {items.length === 0 ? <p className="rounded-xl border border-dashed border-border px-3.5 py-3 text-xs text-muted-foreground">{empty}</p> : (
        <ul className="divide-y divide-border rounded-xl border border-border bg-card shadow-card">
          {items.map(({ href, label, icon: Icon }) => (
            <li key={href}>
              <Link href={href} className="flex items-center gap-2.5 px-3.5 py-2.5 text-[13px] hover:bg-muted">
                <Icon className="size-4 shrink-0 text-muted-foreground" aria-hidden /> <span className="truncate">{label}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** Home: ask a question, or pick up where you left off. People who only view dashboards go to them. */
export default function Home() {
  const { user } = useAuth();
  const router = useRouter();
  const viewer = user.role === "viewer";
  const [chats, setChats] = useState<ChatSummary[]>([]);
  const [dashboards, setDashboards] = useState<DashboardRow[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (viewer) {
      router.replace("/projects");
      return;
    }
    api.chats().then((rows) => setChats(rows.slice(0, 5))).catch(() => undefined);
    api.listDashboards().then((rows) => setDashboards(rows.slice(0, 5))).catch(() => undefined);
  }, [viewer, router]);

  if (viewer) return <Loading />;

  async function ask(prompt: string) {
    setError(null);
    try {
      const started = await api.ask(prompt, null);
      router.push(`/chat/${started.thread_id}`);
    } catch (cause) {
      setError((cause as Error).message);
    }
  }

  return (
    <div className="mx-auto flex min-h-full max-w-3xl flex-col justify-center px-6 py-12">
      <h1 className="text-center text-[28px] font-semibold tracking-tight">What do you want to know?</h1>
      <p className="mt-2 text-center text-sm text-muted-foreground">Ask a question and get an answer from the semantic model, or have Nova build a dashboard.</p>
      <Composer className="mt-8" onSend={ask} autoFocus hint="Answers use the same definitions as your dashboards" />
      {error && <p className="mt-2 text-center text-xs text-destructive" role="alert">{error}</p>}
      <div className="mt-4 flex flex-wrap justify-center gap-2">
        {[{ href: "/builder", label: "Build a dashboard", icon: LayoutDashboard }, { href: "/catalog", label: "Browse the catalog", icon: Library }]
          .map(({ href, label, icon: Icon }) => (
            <Link key={href} href={href} className="group inline-flex items-center gap-1.5 rounded-full border border-border bg-card px-3 py-1.5 text-xs font-medium shadow-card hover:border-primary">
              <Icon className="size-3.5 text-muted-foreground" aria-hidden /> {label}
              <ArrowRight className="size-3 text-muted-foreground transition-transform group-hover:translate-x-0.5" aria-hidden />
            </Link>
          ))}
      </div>
      <div className="mt-10 grid gap-5 sm:grid-cols-2">
        <Recent title="Recent chats" empty="Questions you ask appear here."
          items={chats.map((chat) => ({ href: `/chat/${chat.thread_id}`, label: chat.title, icon: MessageSquare }))} />
        <Recent title="Recent dashboards" empty="Dashboards you can open appear here."
          items={dashboards.map((row) => ({ href: `/projects/${row.project_slug}?sheet=${row.slug}`, label: row.title, icon: LayoutDashboard }))} />
      </div>
    </div>
  );
}
