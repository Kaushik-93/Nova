import type { ChartData, ChartSpec, DashboardSpec } from "@/lib/charts";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:18000";

export type RunEvent = {
  id: number;
  at: string;
  agent: string;
  event: "model_start" | "model" | "tool_start" | "tool_end" | "chart_ready" | "dashboard_ready" | "dashboard_updated"
    | "result" | "learn_step" | "profile_table";
  step?: "schema" | "profile" | "write" | "verify" | "done";
  table?: string;
  done?: number;
  total?: number;
  key?: string;
  title?: string;
  viz?: string;
  slug?: string;
  tool?: string;
  detail?: string;
  text?: string;
  result?: string;
  seconds?: number;
  tokens?: number;
  tools?: string[];
  ok?: boolean;
  index?: number;
  chart?: ChartSpec;
  explanation?: string;
};

export type Timing = {
  turns: number;
  tokens: number;
  agents: Record<string, { turns: number; tokens: number; model_seconds: number; tool_seconds: number }>;
  slowest: { agent: string; label: string; seconds: number }[];
  explanation: string[];
};

export type RunResult = {
  status: string;
  dashboard_slug?: string | null;
  title?: string | null;
  summary?: string;
  warnings?: string[];
  error?: string | null;
};

export type Run = {
  run_id: string;
  thread_id: string;
  kind: "dashboard" | "chat" | "workbook" | "learn";
  prompt: string;
  status: string;
  started_at: string;
  finished_at: string | null;
  wall_seconds: number;
  result: RunResult | null;
  timing: Timing | null;
};

export type Started = { run_id: string; thread_id: string };
export type RunListItem = Started & { prompt: string; status: string; started_at: string; title: string | null; summary: string | null };
export type DashboardRow = { slug: string; thread_id: string; title: string; summary: string; updated_at: string };
export type DashboardDetail = DashboardRow & { prompt: string | null; spec: DashboardSpec | null };
export type Source = {
  slug: string;
  database: string;
  display_name: string;
  status: "new" | "learning" | "ready" | "failed";
  tables: number;
  skill_updated_at: string | null;
  error: string | null;
};
export type Skill = { slug: string; database: string; markdown: string; updated_at: string; edited: boolean; tables: { name: string; rows: number }[] };
export type Column = { name: string; type: string };
export type QueryResult = { columns: Column[]; rows: Record<string, unknown>[]; row_count: number; truncated: boolean; elapsed_ms: number };
export type ShownResult = { chart: ChartSpec; explanation: string };
export type ChatAnswer = { status: string; answer?: string; results?: ShownResult[]; error?: string | null };
export type ChatTurn = { run_id: string; prompt: string; status: string; started_at: string; finished_at: string | null; result: ChatAnswer | null };
export type ChatSummary = { thread_id: string; title: string; turns: number; updated_at: string };
export type WorkbookTab = { id: string; name: string; position: number; chart: ChartSpec | null };
export type Workbook = { slug: string; name: string; updated_at: string; tabs: WorkbookTab[] };
export type WorkbookRow = { slug: string; name: string; updated_at: string; tabs: number };

async function call(path: string, init?: RequestInit): Promise<Response> {
  const response = await fetch(`${API_URL}${path}`, { ...init, headers: { "Content-Type": "application/json", ...init?.headers }, cache: "no-store" });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.error ?? `The API returned ${response.status}`);
  }
  return response;
}

const request = <T>(path: string, init?: RequestInit): Promise<T> => call(path, init).then((response) => response.json());
const send = <T>(method: string, path: string, body: unknown = {}) => request<T>(path, { method, body: JSON.stringify(body) });

export const api = {
  startRun: (prompt: string, threadId: string | null) => send<Started>("POST", "/api/runs", { prompt, thread_id: threadId }),
  getRun: (runId: string) => request<Run>(`/api/runs/${runId}`),
  listRuns: (threadId: string) => request<RunListItem[]>(`/api/runs?thread_id=${encodeURIComponent(threadId)}`),

  sources: () => request<Source[]>("/api/sources"),
  learn: (slug: string) => send<Started>("POST", `/api/sources/${slug}/learn`),
  skill: (slug: string) => request<Skill>(`/api/skills/${slug}`),
  saveSkill: (slug: string, markdown: string) => send<Skill>("PUT", `/api/skills/${slug}`, { markdown }),

  query: (sql: string, limit?: number) => send<QueryResult>("POST", "/api/query", { sql, limit }),
  chart: (chart: ChartSpec) => send<ChartData>("POST", "/api/chart", { chart }),

  listDashboards: () => request<DashboardRow[]>("/api/dashboards"),
  dashboard: (slug: string) => request<DashboardDetail>(`/api/dashboards/${slug}`),
  renameDashboard: (slug: string, title: string) => send<DashboardDetail>("PATCH", `/api/dashboards/${slug}`, { title }),
  deleteDashboard: (slug: string) => send("DELETE", `/api/dashboards/${slug}`),
  chartData: (slug: string, key: string) => send<ChartData>("POST", `/api/dashboards/${slug}/charts/${key}/data`),

  ask: (prompt: string, threadId: string | null, workbookChart: ChartSpec | null = null) =>
    send<Started>("POST", "/api/chats", { prompt, thread_id: threadId, workbook_chart: workbookChart }),
  chats: () => request<ChatSummary[]>("/api/chats"),
  chat: (threadId: string) => request<{ thread_id: string; turns: ChatTurn[] }>(`/api/chats/${encodeURIComponent(threadId)}`),

  workbooks: () => request<WorkbookRow[]>("/api/workbooks"),
  createWorkbook: (name: string | null, chart: ChartSpec | null) => send<{ slug: string }>("POST", "/api/workbooks", { name, chart }),
  workbook: (slug: string) => request<Workbook>(`/api/workbooks/${slug}`),
  renameWorkbook: (slug: string, name: string) => send<Workbook>("PATCH", `/api/workbooks/${slug}`, { name }),
  addTab: (slug: string) => send<WorkbookTab>("POST", `/api/workbooks/${slug}/tabs`, {}),
  saveTab: (slug: string, tabId: string, change: { name?: string; chart?: ChartSpec | null; clear?: boolean }) =>
    send<WorkbookTab>("PUT", `/api/workbooks/${slug}/tabs/${tabId}`, change),
  deleteTab: (slug: string, tabId: string) => send("DELETE", `/api/workbooks/${slug}/tabs/${tabId}`),
  tabToDashboard: (slug: string, tabId: string, target: { dashboard: string | null; title: string | null }) =>
    send<{ dashboard: string; key: string }>("POST", `/api/workbooks/${slug}/tabs/${tabId}/to-dashboard`, target),
};

/** A query's results as a CSV download. Fetched rather than linked, because it's a POST. */
export async function downloadCsv(sql: string, filename = "nova-query.csv") {
  const response = await call("/api/query/csv", { method: "POST", body: JSON.stringify({ sql }) });
  const url = URL.createObjectURL(await response.blob());
  Object.assign(document.createElement("a"), { href: url, download: filename }).click();
  URL.revokeObjectURL(url);
}
