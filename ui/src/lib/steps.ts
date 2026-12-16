import type { RunEvent } from "@/lib/api";

export type Step = {
  id: number;
  label: string;
  detail?: string;
  text?: string;
  seconds?: number;
  tokens?: number;
  running: boolean;
  failed: boolean;
  startedAt: string;
  /** A finished "decided what to do next" step, which says nothing the next step doesn't. */
  quiet?: boolean;
};

export type Stage = { key: string; agent: string; steps: Step[]; seconds: number; running: boolean };

export const AGENT_NAMES: Record<string, string> = { main: "Nova", chat: "Nova", workbook: "Nova", learn: "Nova" };

const TOOL_LABELS: Record<string, string> = {
  load_skill: "Reading the skill",
  run_sql: "Running a query",
  create_chart: "Creating a chart",
  remove_chart: "Removing a chart",
  set_layout: "Laying out the dashboard",
  get_dashboard: "Reading the dashboard",
  finish_dashboard: "Running the final checks",
  show_result: "Showing the answer",
};

export const toolLabel = (tool: string) => TOOL_LABELS[tool] ?? tool;

/** Turns a stream of start and end events into steps, grouped by which agent was working. */
export function toStages(events: RunEvent[]): Stage[] {
  const stages: Stage[] = [];
  const open = new Map<string, Step[]>();

  const stageFor = (agent: string) => {
    const last = stages.at(-1);
    if (last?.agent === agent) return last;
    const stage: Stage = { key: `${agent}-${stages.length}`, agent, steps: [], seconds: 0, running: false };
    stages.push(stage);
    return stage;
  };
  const opened = (key: string, step: Step) => open.set(key, [...(open.get(key) ?? []), step]);
  const close = (key: string) => {
    const waiting = open.get(key);
    return waiting?.shift();
  };

  for (const event of events) {
    if (event.event === "model_start") {
      const step: Step = { id: event.id, label: "Thinking", running: true, failed: false, startedAt: event.at };
      stageFor(event.agent).steps.push(step);
      opened(`${event.agent}:model`, step);
    } else if (event.event === "model") {
      const step = close(`${event.agent}:model`);
      if (step) {
        step.running = false;
        step.seconds = event.seconds;
        step.tokens = event.tokens;
        step.text = event.text || undefined;
        if (event.tools?.length) {
          const names = [...new Set(event.tools.map(toolLabel))];
          step.label = `Decided: ${names.join(", ").toLowerCase()}${event.tools.length > names.length ? ` (${event.tools.length})` : ""}`;
          step.quiet = !step.text;
        } else {
          step.label = "Reported back";
        }
      }
    } else if (event.event === "tool_start") {
      const step: Step = {
        id: event.id, label: toolLabel(event.tool ?? ""), detail: event.detail || undefined,
        running: true, failed: false, startedAt: event.at,
      };
      stageFor(event.agent).steps.push(step);
      opened(`${event.agent}:${event.tool}`, step);
    } else if (event.event === "tool_end") {
      const step = close(`${event.agent}:${event.tool}`);
      if (step) {
        step.running = false;
        step.seconds = event.seconds;
        step.failed = event.ok === false;
        if (event.result) step.text = event.result;
      }
    }
  }
  for (const stage of stages) {
    stage.running = stage.steps.some((step) => step.running);
    stage.seconds = stage.steps.reduce((sum, step) => sum + (step.seconds ?? 0), 0);
  }
  return stages;
}

/** The step happening right now, for the status line. */
export function currentStep(stages: Stage[]): { agent: string; step: Step } | null {
  for (const stage of [...stages].reverse()) {
    const step = [...stage.steps].reverse().find((candidate) => candidate.running);
    if (step) return { agent: stage.agent, step };
  }
  return null;
}

export type MilestoneState = "pending" | "active" | "done";
export type Milestone = { id: string; label: string; state: MilestoneState; seconds: number | null; note?: string };

const MILESTONES = [
  { id: "understand", label: "Reading about your data" },
  { id: "data", label: "Checking the numbers" },
  { id: "charts", label: "Building charts" },
  { id: "finish", label: "Final checks" },
];
const STAGE_OF: Record<string, number> = { run_sql: 1, create_chart: 2, remove_chart: 2, set_layout: 2, get_dashboard: 2, finish_dashboard: 3 };

/** A dashboard run as four plain stages, for people who don't want the raw steps. Stages only move forward. */
export function toMilestones(events: RunEvent[], status: string | undefined, now: number): Milestone[] {
  const spent = MILESTONES.map(() => 0);
  let current = 0;
  let enteredAt: number | null = null;

  for (const event of events) {
    const at = new Date(event.at).getTime();
    enteredAt ??= at;
    const target = event.event === "tool_start" ? STAGE_OF[event.tool ?? ""] : undefined;
    if (target !== undefined && target > current) {
      spent[current] += at - enteredAt;
      current = target;
      enteredAt = at;
    }
  }

  const complete = status === "finished";
  const stopped = status !== undefined && status !== "running" && !complete;
  const lastEvent = events.at(-1);
  const end = (complete || stopped) && lastEvent ? new Date(lastEvent.at).getTime() : now;
  if (enteredAt !== null) spent[current] += Math.max(end - enteredAt, 0);
  const charts = new Set(events.filter((event) => event.event === "chart_ready").map((event) => event.key)).size;

  return MILESTONES.map((milestone, index) => {
    const state: MilestoneState = complete || index < current ? "done" : index === current && !stopped ? "active" : "pending";
    const note = index === 2 && charts ? `${charts} ready` : undefined;
    return { ...milestone, state, seconds: enteredAt !== null && index <= current ? spent[index] / 1000 : null, note };
  });
}
