/** Building a query by hand, as a workbook tab does: a chart spec (lib/charts.ts) changed one member,
 *  filter or window at a time. The server checks every spec, so these only keep it tidy. */

import type { QueryFilter, SemanticMember } from "@/lib/api";
import type { ChartSpec, Viz } from "@/lib/charts";

export type Grain = NonNullable<ChartSpec["grain"]>;
export const GRAINS: Grain[] = ["day", "week", "month", "quarter", "year"];
export const PERIODS = [null, 1, 3, 6, 12, 24, 36] as const;
export const OPERATORS: { value: string; label: string; needsValues: boolean }[] = [
  { value: "equals", label: "is", needsValues: true },
  { value: "notEquals", label: "is not", needsValues: true },
  { value: "contains", label: "contains", needsValues: true },
  { value: "gt", label: ">", needsValues: true },
  { value: "gte", label: "≥", needsValues: true },
  { value: "lt", label: "<", needsValues: true },
  { value: "lte", label: "≤", needsValues: true },
  { value: "set", label: "is set", needsValues: false },
  { value: "notSet", label: "is not set", needsValues: false },
];
export const VIZ_CHOICES: { value: Viz; label: string }[] = [
  { value: "table", label: "Table" }, { value: "bar", label: "Bar" }, { value: "line", label: "Line" }, { value: "area", label: "Area" },
  { value: "big_number", label: "Number" }, { value: "big_number_trend", label: "Number with trend" }, { value: "pie", label: "Pie" },
  { value: "pivot", label: "Pivot" }, { value: "scatter", label: "Scatter" }, { value: "heatmap", label: "Heatmap" },
  { value: "treemap", label: "Treemap" }, { value: "funnel", label: "Funnel" }, { value: "world_map", label: "World map" },
];

const MEASURE_TYPES = new Set(["count", "count_distinct", "sum", "avg", "min", "max", "number"]);
export const isMeasure = (member: Pick<SemanticMember, "type">) => MEASURE_TYPES.has(member.type);

/** A chart key from a name: what the server accepts, snake_case and short. */
export function keyFor(name: string): string {
  const key = name.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 40);
  return /^[a-z]/.test(key) ? key : `q_${key}`.slice(0, 40).replace(/_+$/, "") || "query";
}

export function emptyChart(title: string): ChartSpec {
  return { key: keyFor(title), title, viz: "table", measures: [], dimensions: [], filters: [] };
}

export const hasMembers = (chart: ChartSpec) => chart.measures.length + chart.dimensions.length > 0 || Boolean(chart.time_dimension && chart.grain);

/** The chart that fits what's chosen, until someone picks one themselves. */
export function autoViz(chart: ChartSpec): Viz {
  const measures = chart.measures.length, dimensions = chart.dimensions.length;
  if (measures && chart.time_dimension && chart.grain && dimensions <= 1) return "line";
  if (measures === 1 && dimensions === 0) return "big_number";
  if (measures && dimensions === 1) return "bar";
  return "table";
}

/** Adds or removes a member. A time dimension becomes the query's time, by month over the last
 *  12 complete months to start with. */
export function toggle(chart: ChartSpec, member: SemanticMember): ChartSpec {
  if (member.type === "time") {
    if (chart.time_dimension === member.name) return { ...chart, time_dimension: null, grain: null, periods: null, time_axis: null };
    return { ...chart, time_dimension: member.name, grain: chart.grain ?? "month", periods: chart.periods ?? 12 };
  }
  const list = isMeasure(member) ? "measures" : "dimensions";
  const current = chart[list];
  const next = current.includes(member.name) ? current.filter((name) => name !== member.name) : [...current, member.name];
  return { ...chart, [list]: next };
}

export const filtersOf = (chart: ChartSpec): QueryFilter[] => chart.filters ?? [];

export const withFilters = (chart: ChartSpec, filters: QueryFilter[]): ChartSpec => ({ ...chart, filters });

/** The same query as a table, with a row per period when there's a grain: the Results view. */
export function asResults(chart: ChartSpec): ChartSpec {
  return { ...chart, viz: "table", measures: [...chart.measures, ...(chart.line_measures ?? [])], line_measures: [],
    dimensions: [...chart.dimensions, ...(chart.pivot_columns ?? [])], pivot_columns: [],
    time_axis: chart.time_dimension && chart.grain ? true : null, totals: chart.totals };
}

/** Only what a chart of this kind uses, so a spec stays valid when its kind changes. */
export function withViz(chart: ChartSpec, viz: Viz): ChartSpec {
  return { ...chart, viz, line_measures: viz === "combo" ? chart.line_measures : [], pivot_columns: viz === "pivot" ? chart.pivot_columns : [],
    time_axis: viz === "table" ? null : chart.time_axis };
}

export function windowLabel(chart: ChartSpec): string {
  if (!chart.time_dimension || !chart.grain) return "";
  return chart.periods ? `Last ${chart.periods} ${chart.grain}${chart.periods === 1 ? "" : "s"}` : "All time";
}
