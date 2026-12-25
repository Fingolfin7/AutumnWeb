import type { ChartConfiguration, TooltipItem } from "chart.js";
import type { components, paths } from "@/api/schema";

type S = components["schemas"];
type ServerQuery = paths["/api/v2/reports/charts/"]["get"]["parameters"]["query"];

export type TallyRow = S["ChartTallyRow"];
export type StatusRow = S["ChartStatusRow"];
export type BubbleRow = S["ChartBubbleRow"];
export type ScatterRow = S["ChartScatterRow"];
export type DailySeriesRow = S["ChartDailySeriesRow"];
/** One row per day tracked, oldest first. */
export type DailyTotalRow = S["ChartDailyTotalRow"];
export type HeatmapRow = S["ChartHeatmapCell"];
export type HistogramRow = S["ChartHistogramRow"];
export type WordRow = S["ChartWordRow"];
export type RadarRow = S["ChartRadarRow"];
export type Hierarchy = S["ChartHierarchyResponse"];

/** `context` is an id or "all", which the schema's number leaves out. */
export type ChartQuery = Omit<ServerQuery, "context"> & { context: string };
/** The server's kinds, and the two drawn here from another kind's payload. */
export type ChartKind = ServerQuery["chart_type"] | "lanes" | "rings";

/* Chart.js configurations are built for several controller types (some from
   plugins), so a builder's result is deliberately loosely typed. */
export type AnyConfig = ChartConfiguration<any, any, any>;

/* A tooltip callback's argument. Configs are loosely typed (see AnyConfig), so
   there is no contextual type to infer it from; `parsed` is whatever the
   controller produced. */
export type TT = TooltipItem<any>;
