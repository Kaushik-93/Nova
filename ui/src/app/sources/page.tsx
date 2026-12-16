"use client";

import { BookOpen, Database, Loader2, RotateCw, Sparkles } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { LearnProgress } from "@/app/sources/learn-progress";
import { Page } from "@/components/page";
import { EmptyState, ErrorState, Loading } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { api, type Source } from "@/lib/api";

const POLL_MS = 4000;
const DATE = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric" });

export default function SourcesPage() {
  const [rows, setRows] = useState<Source[] | null>(null);
  const [runs, setRuns] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => { api.sources().then(setRows).catch((cause) => setError(cause.message)); }, []);
  useEffect(load, [load]);

  // A page opened while a source is being learned has no run to follow, so it watches the list.
  const learning = rows?.some((source) => source.status === "learning" && !runs[source.slug]);
  useEffect(() => {
    if (!learning) return;
    const timer = setInterval(load, POLL_MS);
    return () => clearInterval(timer);
  }, [learning, load]);

  async function learn(slug: string) {
    setError(null);
    try {
      const started = await api.learn(slug);
      setRuns((current) => ({ ...current, [slug]: started.run_id }));
      load();
    } catch (cause) {
      setError((cause as Error).message);
    }
  }

  return (
    <Page title="Sources" icon={<Database className="size-4" />} width="narrow"
      description="Each ClickHouse database is a source. Nova learns one by profiling it and writing a skill: notes on its tables, joins and metrics.">
      {error && <ErrorState message={error} />}
      {!rows && !error && <Loading />}
      {rows?.length === 0 && <EmptyState title="No databases found">Create a database in ClickHouse and it appears here.</EmptyState>}

      {rows && rows.length > 0 && (
        <Card className="divide-y divide-border">
          {rows.map((source) => {
            const busy = source.status === "learning";
            return (
              <div key={source.slug}>
                <div className="flex items-center gap-3 px-4 py-3">
                  <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground"><Database className="size-4" /></span>
                  <div className="min-w-0 flex-1">
                    <h2 className="text-[13px] font-semibold">{source.display_name}</h2>
                    <p className="text-xs text-muted-foreground">
                      <span className="font-mono text-[11px]">{source.database}</span> · {source.tables} table{source.tables === 1 ? "" : "s"}
                      {source.skill_updated_at && <> · learned {DATE.format(new Date(source.skill_updated_at))}</>}
                    </p>
                    {source.status === "failed" && source.error && !runs[source.slug] && <p className="mt-0.5 text-xs text-destructive">{source.error}</p>}
                  </div>
                  {busy && <Badge variant="primary"><Loader2 className="size-3 animate-spin" /> Learning</Badge>}
                  {!busy && source.status === "failed" && <Badge variant="warning">Failed</Badge>}
                  {!busy && source.status === "ready" && (
                    <Link href={`/skills/${source.slug}`} className="inline-flex h-8 items-center gap-1.5 rounded-lg px-2.5 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground">
                      <BookOpen className="size-3.5" /> Skill
                    </Link>
                  )}
                  {!busy && (
                    <Button variant={source.status === "new" ? "default" : "outline"} size="sm" onClick={() => learn(source.slug)}>
                      {source.status === "new" ? <><Sparkles className="size-3.5" /> Learn</> : <><RotateCw className="size-3.5" /> Relearn</>}
                    </Button>
                  )}
                </div>
                {runs[source.slug] && (
                  <LearnProgress runId={runs[source.slug]} onDone={load} />
                )}
              </div>
            );
          })}
        </Card>
      )}
    </Page>
  );
}
