import { useQuery } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { bootstrap, type Bootstrap } from "@/bootstrap";
import type { RelatedState } from "@/features/search/similarity";
import type { ChartQuery } from "./payloads";

interface ChartResult {
  data: unknown;
  /** X-Autumn-Related of this very response, kept with the payload so a
      cached chart brings back its own state. */
  related: RelatedState;
}

export function parseRelatedHeader(value: string | null): RelatedState {
  return value === "included" || value === "unavailable" ? value : null;
}

/* The schema types the context as a number, without "all", so the query is
   cast. */
export async function fetchChart(query: ChartQuery): Promise<ChartResult> {
  const request = api.GET("/api/v2/reports/charts/", { params: { query: query as never } });
  const data = await unwrap(request);
  const { response } = await request;
  return { data, related: parseRelatedHeader(response.headers.get("X-Autumn-Related")) };
}

/* Reports are cheap to recompute but not free: a payload per query stays
   fresh for a few minutes, so flipping between chart types you have already
   seen is instant. Refresh invalidates the lot. */
export const CHART_STALE = 5 * 60_000;

export function useChartData(query: ChartQuery, enabled: boolean) {
  return useQuery({
    queryKey: keys.reports("charts", query),
    queryFn: () => fetchChart(query),
    enabled,
    staleTime: CHART_STALE,
  });
}

/* Whether meaning-based ("related") search can work at all: AI features on
   and an OpenAI key stored. Same rule as
   core.services.semantic_search.semantic_search_available, read from the
   bootstrap profile (kept current by the Profile page after it saves). */
export function semanticSearchAvailable(profile: Pick<Bootstrap["profile"], "ai_features_enabled" | "openai_key_configured"> = bootstrap().profile): boolean {
  return profile.ai_features_enabled && profile.openai_key_configured;
}
