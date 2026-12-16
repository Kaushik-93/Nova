"use client";

import { ArrowLeft, BookOpen, Pencil } from "lucide-react";
import Link from "next/link";
import { use, useEffect, useState } from "react";

import { Markdown } from "@/components/markdown";
import { ErrorState, Loading } from "@/components/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { api, type Skill } from "@/lib/api";

const DATE = new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" });

/** A source's skill: what Nova learned about it, which a person can correct. */
export default function SkillPage({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = use(params);
  const [skill, setSkill] = useState<Skill | null>(null);
  const [draft, setDraft] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { api.skill(slug).then(setSkill).catch((cause) => setError(cause.message)); }, [slug]);

  async function save() {
    if (draft === null) return;
    setSaving(true);
    setError(null);
    try {
      setSkill(await api.saveSkill(slug, draft));
      setDraft(null);
    } catch (cause) {
      setError((cause as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="flex min-h-full flex-col">
      <header className="sticky top-0 z-20 flex min-h-14 shrink-0 items-center gap-3 border-b border-border bg-card px-4 py-2 sm:px-6">
        <Link href="/sources" aria-label="All sources" className="text-muted-foreground hover:text-foreground"><ArrowLeft className="size-4" /></Link>
        <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-accent text-primary"><BookOpen className="size-4" /></span>
        <div className="min-w-0 flex-1">
          <h1 className="truncate text-[15px] font-semibold tracking-tight">{skill?.database ?? slug}</h1>
          {skill && <p className="text-xs text-muted-foreground">Updated {DATE.format(new Date(skill.updated_at))}</p>}
        </div>
        {skill?.edited && <Badge>Edited by a person</Badge>}
        {skill && (draft === null ? (
          <Button variant="outline" size="sm" onClick={() => setDraft(skill.markdown)}><Pencil className="size-3.5" /> Edit</Button>
        ) : (
          <>
            <Button variant="ghost" size="sm" onClick={() => setDraft(null)} disabled={saving}>Cancel</Button>
            <Button size="sm" onClick={save} disabled={saving}>{saving ? "Saving…" : "Save"}</Button>
          </>
        ))}
      </header>

      <div className="mx-auto w-full max-w-6xl flex-1 space-y-4 p-4 sm:p-6">
        {error && <ErrorState message={error} />}
        {!skill && !error && <Loading />}
        {skill && (
          <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_240px]">
            <Card className="min-w-0 p-5">
              {draft === null ? <Markdown>{skill.markdown}</Markdown> : (
                <textarea value={draft} onChange={(e) => setDraft(e.target.value)} aria-label="Skill" spellCheck={false}
                  className="min-h-[70vh] w-full resize-y rounded-lg border border-border bg-background p-3 font-mono text-xs leading-relaxed outline-none focus:border-primary" />
              )}
            </Card>
            <Card className="h-fit p-4">
              <h2 className="mb-2 text-xs font-semibold">Tables</h2>
              <ul className="space-y-1 text-xs">
                {skill.tables.map((table) => (
                  <li key={table.name} className="flex justify-between gap-2">
                    <span className="truncate font-mono text-[11px]">{table.name}</span>
                    <span className="tabular-nums text-muted-foreground">{table.rows.toLocaleString()}</span>
                  </li>
                ))}
              </ul>
            </Card>
          </div>
        )}
      </div>
    </div>
  );
}
