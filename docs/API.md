# Nova Lite API

The HTTP API the UI talks to. There is no sign-in: every endpoint is open to whoever can reach the
API, so run Nova on a trusted network. Errors are `{"error": "<message>"}` with a 4xx or 5xx status.

Data lives in ClickHouse. Each ClickHouse database is a **source**. Nova "learns" a source by
profiling its tables and having the model write a **skill**: a markdown file
(`skills/<database>/SKILL.md`) that describes the tables, how they join, how the key metrics are
calculated in ClickHouse SQL, and what to watch out for. The agents read the skill and write SQL
themselves; there is no semantic layer. Every query runs read-only, with a time limit and a row limit.

## Charts

A chart is a ClickHouse query plus how to draw it. `measures`, `dimensions`, `time_dimension` and the
other column fields name **columns of the query's result**.

```ts
type ChartSpec = {
  key: string;            // snake_case, unique within a dashboard
  title: string;
  subtitle?: string | null;
  viz: Viz;               // same 29 kinds as before
  sql: string;            // one SELECT (or WITH … SELECT) in ClickHouse SQL
  measures: string[];     // numeric result columns
  dimensions: string[];   // category result columns
  time_dimension?: string | null; // a result column holding the period start (bucketed in SQL)
  grain?: "day" | "week" | "month" | "quarter" | "year" | null; // how that column is bucketed, for labels
  time_axis?: boolean | null;
  labels?: Record<string, string>;                             // column -> display name
  formats?: Record<string, "currency" | "percent" | "number">; // column -> number format
  descending?: boolean;
  horizontal?: boolean;
  stacking?: "none" | "stacked" | "percent";
  donut?: boolean;
  line_measures?: string[];
  pivot_columns?: string[];
  totals?: boolean;
  distribute_across?: string[];
  value_dimension?: string | null;
  bins?: number;
  gauge_min?: number;
  gauge_max?: number | null;
  target?: number | null;
  bullet_ranges?: number[];
  country_codes?: "cca2" | "cca3" | "name";
  tree_root?: string | null;
};

type DashboardSpec = { title: string; charts: ChartSpec[]; rows: { key: string; width: number }[][] };

// A chart's data. `annotation` is built from the spec's labels and formats, in the shape the chart
// renderer already reads.
type ChartData = {
  key: string;
  sql: string;
  columns: { name: string; type: string }[];
  rows: Record<string, unknown>[];   // numbers are JSON numbers; dates and times are "YYYY-MM-DDTHH:MM:SS.000"
  row_count: number;
  truncated: boolean;
  annotation: { measures?: Record<string, {title?: string; format?: string}>; dimensions?: Record<string, {title?: string}> };
};
```

The time column's value is the period start, so a row's time key is just `time_dimension`
(no `.grain` suffix).

## Endpoints

### Basics
- `GET /api/health` → `{"status": "ok"}`
- `GET /api/config` → `{model, provider}`

### Sources and skills
- `GET /api/sources` → `Source[]`, every database in ClickHouse except the system ones:
  `{slug, database, display_name, status: "new" | "learning" | "ready" | "failed", tables: number, skill_updated_at: string | null, error: string | null}`.
  `slug` is the database name.
- `POST /api/sources/{slug}/learn` → `{run_id, thread_id}`. Profiles the database and writes its skill.
  Follow it on the run's event stream (below): `learn_step` and `profile_table` events, then the run ends.
- `GET /api/skills/{slug}` → `{slug, database, markdown, updated_at, edited: boolean, tables: {name, rows}[]}`
- `PUT /api/skills/{slug}` body `{markdown}` → the same shape. A person's edit; the agents use it from then on.

### Queries
- `POST /api/query` body `{sql, limit?}` → `{columns: {name, type}[], rows, row_count, truncated, elapsed_ms}`
- `POST /api/query/csv` body `{sql}` → `text/csv` download
- `POST /api/chart` body `{chart: ChartSpec}` → `ChartData`. Runs one chart, for chat answers and workbooks.

### Runs (agent work, streamed)
A run is one turn of an agent: building a dashboard (`kind: "dashboard"`), answering a question
(`chat`), a workbook's Ask AI (`workbook`), or learning a source (`learn`).

- `POST /api/runs` body `{prompt, thread_id?}` → `{run_id, thread_id}`. Builds a dashboard; a follow-up
  in the same thread changes the same dashboard.
- `GET /api/runs?thread_id=` → `{run_id, thread_id, prompt, status, started_at, title, summary}[]`
- `GET /api/runs/{run_id}` → `{run_id, thread_id, kind, prompt, status, started_at, finished_at, wall_seconds, result, timing}`.
  `status` is `running | finished | partial | failed | interrupted`. For a dashboard run `result` is
  `{status, dashboard_slug, title, summary, warnings, error}`.
- `GET /api/runs/{run_id}/events?after=` → server-sent events. Each `step` event's data is
  `{id, at, agent, event, ...}`; a final `end` event carries `{status}`. `event` is one of:
  `model_start`, `model` (`seconds, tokens, tools, text`), `tool_start` (`tool, detail`), `tool_end`
  (`tool, seconds, ok, result?`), `chart_ready` (`key, title, viz, slug`), `dashboard_ready` /
  `dashboard_updated` (`slug, title`), `result` (`index, chart, explanation`; chat),
  `learn_step` (`step: "schema" | "profile" | "write" | "verify" | "done"`), `profile_table` (`table, done, total`).
  Tool names: `load_skill`, `run_sql`, `create_chart`, `remove_chart`, `set_layout`, `get_dashboard`,
  `finish_dashboard`, `show_result`.

### Dashboards
- `GET /api/dashboards` → `{slug, thread_id, title, summary, updated_at}[]`
- `GET /api/dashboards/{slug}` → `{slug, thread_id, title, summary, updated_at, prompt, spec: DashboardSpec | null}`
- `PATCH /api/dashboards/{slug}` body `{title}` → the same shape
- `DELETE /api/dashboards/{slug}` → `{}`
- `POST /api/dashboards/{slug}/charts/{key}/data` body `{}` → `ChartData`

### Analytics chat
- `POST /api/chats` body `{prompt, thread_id?, workbook_chart?: ChartSpec}` → `{run_id, thread_id}`
- `GET /api/chats` → `{thread_id, title, turns, updated_at}[]`
- `GET /api/chats/{thread_id}` → `{thread_id, turns: {run_id, prompt, status, started_at, finished_at, result}[]}`;
  `result` is `{status, answer, results: {chart: ChartSpec, explanation}[], error}`.

### Workbooks
A workbook is a set of tabs; each tab holds one chart (its SQL and how to draw it) or nothing yet.
- `GET /api/workbooks` → `{slug, name, updated_at, tabs: number}[]`
- `POST /api/workbooks` body `{name?, chart?}` → `{slug}`
- `GET /api/workbooks/{slug}` → `{slug, name, updated_at, tabs: {id, name, position, chart}[]}`
- `PATCH /api/workbooks/{slug}` body `{name}` → the workbook
- `DELETE /api/workbooks/{slug}` → `{}`
- `POST /api/workbooks/{slug}/tabs` body `{chart?}` → the tab
- `PUT /api/workbooks/{slug}/tabs/{id}` body `{name?, chart?, clear?}` → the tab
- `DELETE /api/workbooks/{slug}/tabs/{id}` → `{}`
- `POST /api/workbooks/{slug}/tabs/{id}/to-dashboard` body `{dashboard: slug | null, title: string | null}`
  → `{dashboard, key}`. Adds the tab's chart to an existing dashboard, or to a new one titled `title`.
