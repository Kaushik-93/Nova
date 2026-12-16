"use client";

import { CheckCircle2, Circle, Loader2, XCircle } from "lucide-react";
import { useEffect } from "react";

import { useRun } from "@/lib/use-run";
import { cn } from "@/lib/utils";

const STEPS = [
  { key: "schema", label: "Reading the tables" },
  { key: "profile", label: "Profiling the data" },
  { key: "write", label: "Writing the skill" },
  { key: "verify", label: "Checking it" },
] as const;

/** A learn run as it happens: its steps, and which table is being profiled. */
export function LearnProgress({ runId, onDone }: { runId: string; onDone: () => void }) {
  const { events, run } = useRun(runId);
  const finished = Boolean(run && run.status !== "running");
  useEffect(() => { if (finished) onDone(); }, [finished]); // eslint-disable-line react-hooks/exhaustive-deps

  const current = events.findLast((event) => event.event === "learn_step")?.step;
  const position = current === "done" ? STEPS.length : STEPS.findIndex((step) => step.key === current);
  const failed = finished && run?.status !== "finished";
  const table = events.findLast((event) => event.event === "profile_table");

  return (
    <div className="border-t border-border px-4 py-3" role="status">
      {failed && <p className="mb-2 text-xs text-destructive">{run?.result?.error ?? "Learning stopped before it finished."}</p>}
      <ol className="space-y-1.5">
        {STEPS.map((step, index) => {
          const done = run?.status === "finished" || index < position;
          const active = index === position && !done;
          return (
            <li key={step.key} className={cn("flex items-center gap-2 text-xs", !done && !active && "text-muted-foreground")}>
              {done ? <CheckCircle2 className="size-3.5 text-success" />
                : active && failed ? <XCircle className="size-3.5 text-destructive" />
                : active ? <Loader2 className="size-3.5 animate-spin text-primary" />
                : <Circle className="size-3.5" />}
              <span>{step.label}{active && step.key === "profile" && table ? `: ${table.table} (${table.done} of ${table.total})` : ""}</span>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
