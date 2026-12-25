import { useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { faDownload } from "@fortawesome/free-solid-svg-icons";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { AppLink, urls } from "@/app/links";
import { BackLink } from "@/app/PageHistory";
import { Icon } from "@/components/Icon";
import { Empty, ErrorState, Skeleton } from "@/components/states";
import { pluralize } from "@/lib/format";

type Attempts = components["schemas"]["RecommendationUsageAttempts"];

const PERIODS = [7, 30, 90];

const tokens = (total: number | null, part: number | null, partLabel: string) =>
  total === null ? "unknown" : `${total.toLocaleString("en-US")}${part ? ` (${part.toLocaleString("en-US")} ${partLabel})` : ""}`;

/* What Luna and the other recommendation calls used, and roughly cost. */
export default function RecommendationUsagePage() {
  const [params] = useSearchParams();
  const requested = Number(params.get("days"));
  const days = PERIODS.includes(requested) ? requested : 7;
  const usage = useQuery({
    queryKey: [...keys.recommendations("usage"), days],
    queryFn: () => unwrap(api.GET("/api/v2/recommendations/usage/", { params: { query: { days } } })),
  });

  return (
    <>
      <BackLink fallback={urls.timers()} />
      <div className="desk-head">
        <h1 className="page-title">Recommendation usage</h1>
        <nav className="action-row" aria-label="Period">
          {PERIODS.map((period) => (
            <AppLink
              key={period}
              className={`btn ${period === days ? "btn--primary" : "btn--quiet"}`}
              href={urls.recommendationUsage(period)}
              aria-current={period === days ? "page" : undefined}
              replace
            >
              {period} days
            </AppLink>
          ))}
          <a className="btn btn--ghost" href={`/timers/recommendation-usage/${days}.csv`} download>
            <Icon icon={faDownload} /> Download CSV
          </a>
        </nav>
      </div>

      {usage.isError ? (
        <ErrorState error={usage.error} onRetry={() => void usage.refetch()} />
      ) : !usage.data ? (
        <Skeleton lines={5} />
      ) : usage.data.attempts.length ? (
        usage.data.attempts.map((row) => <UsageGroup key={`${row.provider} ${row.model} ${row.effort} ${row.auth_route}`} row={row} />)
      ) : (
        <Empty>No provider usage recorded in the last {days} days.</Empty>
      )}
      {usage.data?.cache_hits.length ? (
        <section className="slab slab-pad">
          <h2 className="field-label">Answered from cache, at no cost</h2>
          <div className="meta-list">
            {usage.data.cache_hits.map((hit) => (
              <Row key={hit.provider} label={hit.provider} value={pluralize(hit.count, "time")} />
            ))}
          </div>
        </section>
      ) : null}
      <p className="muted u-mt-4">
        Costs are estimates at API prices, not a bill for a ChatGPT login. They can be too low: attempts that reported no usage, and cache writes the
        provider didn't report, aren't counted.
      </p>
    </>
  );
}

function UsageGroup({ row }: { row: Attempts }) {
  return (
    <section className="slab slab-pad">
      <h2 className="field-label">
        {[row.provider, row.model, row.effort, row.auth_route === "oauth" ? "ChatGPT login" : "API key"].filter(Boolean).join(" · ")}
      </h2>
      <div className="meta-list">
        <Row label="Attempts" value={`${row.calls}${row.failures ? `, ${row.failures} failed` : ""}`} />
        <Row label="Average time" value={`${(row.average_ms / 1000).toFixed(1)} s`} />
        <Row label="Input tokens" value={tokens(row.input_tokens_total, row.cached_tokens_total, "cached")} />
        <Row label="Output tokens" value={tokens(row.output_tokens_total, row.reasoning_tokens_total, "reasoning")} />
        <Row label="Estimated cost" value={row.cost_usd === null ? "unknown" : `$${row.cost_usd.toFixed(4)}`} />
        {row.known_cost < row.calls ? <Row label="Cost known for" value={`${row.known_cost} of ${pluralize(row.calls, "attempt")}`} /> : null}
      </div>
    </section>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="meta-row">
      <span className="meta-label">{label}</span>
      <span className="meta-value">{value}</span>
    </div>
  );
}
