import { faBullseye, faPen, faPlus } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { Disclose } from "@/components/Disclose";
import { AppLink, urls } from "@/app/links";
import { useAllProjects, useContexts, useTags } from "@/api/meta";
import type { Commitment } from "@/api/types";
import { periodLabel } from "@/features/commitments/formModel";
import { CommitmentTarget } from "@/features/commitments/RelatedCommitments";
import { aggregationLabel } from "@/features/commitments/scope";
import { pluralize } from "@/lib/format";
import { useRecentPeriods, useSubprojectNames } from "./api";
import { commitmentRuleLines, formatSigned, unnamedSubprojectIds, type NameLookup } from "./logic";
import { formatValue } from "./plan";

/* The commitments that apply to a project or subproject. Callers filter; this shows. */
export function CommitmentsPanel({
  commitments,
  addUrl,
  entityLabel,
  knownSubprojects,
}: {
  commitments: Commitment[];
  addUrl: string;
  entityLabel: "project" | "subproject";
  /** Subproject names already at hand; others named in rules are fetched. */
  knownSubprojects: Map<number, string>;
}) {
  const projects = useAllProjects();
  const tags = useTags();
  const contexts = useContexts();
  const missing = unnamedSubprojectIds(commitments, knownSubprojects);
  const fetched = useSubprojectNames(missing);

  const names: NameLookup = {
    tags: new Map((tags.data ?? []).map((t) => [t.id, t.name])),
    projects: new Map((projects.data ?? []).map((p) => [p.id, p.name])),
    contexts: new Map((contexts.data ?? []).map((c) => [c.id, c.name])),
    subprojects: new Map([...knownSubprojects, ...fetched]),
  };

  return (
    <Disclose id="commitments" icon={faBullseye} iconClass="text-cyan" title="Commitments" summary={commitments.length} className="commitment-section">
      {commitments.length ? (
        <div className="band-list">
          {commitments.map((commitment) => {
            const period = commitment.current_period;
            const timeBased = commitment.commitment_type === "time";
            const rules = commitmentRuleLines(commitment, names);
            const balance = commitment.balance;
            const surplus = commitment.current_surplus;
            return (
              <article className="band commit" key={commitment.id}>
                <header className="commit-head">
                  <CommitmentTarget c={commitment} tagColor={tags.data?.find((t) => t.id === commitment.target.id)?.color} />
                  <span className="commit-kind">({aggregationLabel(commitment.aggregation_type)})</span>
                  {!commitment.active ? <span className="badge-paused">paused</span> : null}
                  <span className="commit-period">{periodLabel(commitment.period)}</span>
                </header>

                {commitment.active ? (
                  <>
                    <p className="commit-figures">
                      <span className="commit-actual">{Math.round(period.accrued)}</span>
                      <span className="commit-goal">
                        / {formatValue(period.target)}
                        {timeBased ? "m" : " sessions"}
                      </span>
                      <span className="commit-pct">{Math.round(period.percentage ?? 0)}%</span>
                    </p>
                    <div className="meter">
                      <div className={`meter-fill ${period.status ?? ""}`} style={{ width: `${Math.round(period.percentage ?? 0)}%` }} />
                    </div>

                    {commitment.banking_enabled ? (
                      <div className="bank-row">
                        <div className="bank-cell">
                          <span className="bank-label">Bank (reconciled)</span>
                          <span className={`bank-value ${balance >= 0 ? "text-green" : "text-red"}`}>{formatSigned(balance, timeBased)}</span>
                        </div>
                        <div className="bank-cell">
                          <span className="bank-label">This period (unbanked)</span>
                          <span className={`bank-value ${surplus >= 0 ? "text-green" : "text-red"}`}>{formatSigned(surplus, timeBased)}</span>
                        </div>
                      </div>
                    ) : null}
                    <CommitmentRecord commitmentId={commitment.id} period={commitment.period} />
                  </>
                ) : null}

                {rules.length ? (
                  <div className="commit-rules">
                    {rules.map((line) => (
                      <p className="commit-rule-line" key={line}>
                        {line}
                      </p>
                    ))}
                  </div>
                ) : null}

                <div className="commit-foot">
                  <AppLink className="btn btn--ghost" href={urls.updateCommitment(commitment.id)}>
                    <Icon icon={faPen} /> Edit commitment
                  </AppLink>
                </div>
              </article>
            );
          })}
        </div>
      ) : (
        <p className="empty">No commitments apply to this {entityLabel} yet.</p>
      )}

      <div className="slab-foot">
        <AppLink className="btn btn--primary" href={addUrl}>
          <Icon icon={faPlus} /> Add commitment
        </AppLink>
      </div>
    </Disclose>
  );
}

const PERIOD_NOUN: Record<Commitment["period"], string> = {
  daily: "day",
  weekly: "week",
  fortnightly: "fortnight",
  monthly: "month",
  quarterly: "quarter",
  yearly: "year",
};

/* How the commitment has gone lately: "Met 6 of the last 8 weeks", with one
   mark per closed period, oldest on the left. Judged against each period's
   own target, not the bank. Nothing until a period has closed. */
function CommitmentRecord({ commitmentId, period }: { commitmentId: number; period: Commitment["period"] }) {
  const periods = useRecentPeriods(commitmentId).data;
  if (!periods?.length) return null;
  const oldestFirst = [...periods].reverse();
  const met = periods.filter((p) => p.met).length;
  const noun = PERIOD_NOUN[period];
  const label = `the last ${periods.length === 1 ? noun : pluralize(periods.length, noun)}`;
  return (
    <div className="commit-record">
      <ol className="commit-record-marks" aria-hidden="true">
        {oldestFirst.map((p) => (
          <li key={p.period_start} className={p.met ? "is-met" : undefined} title={`${p.period_start.slice(0, 10)}: ${p.met ? "met" : "missed"}`} />
        ))}
      </ol>
      <span className="commit-record-text">
        {met === periods.length ? `Met every one of ${label}` : `Met ${met} of ${label}`}
      </span>
    </div>
  );
}
