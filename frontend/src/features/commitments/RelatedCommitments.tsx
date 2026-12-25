import { faBullseye, faPen, faPlus } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { Disclose } from "@/components/Disclose";
import { Empty, ErrorState, Skeleton } from "@/components/states";
import { AppLink, urls } from "@/app/links";
import { useAllProjects, useContexts, useTags } from "@/api/meta";
import type { Commitment } from "@/api/types";
import { commitmentRuleLines } from "@/features/projects/logic";
import { pluralize } from "@/lib/format";
import { useAllSubprojects, useCommitmentsAppliedTo, useRecentPeriods } from "./api";
import { needsSubprojects, type EntityKind } from "./applies";
import { CommitmentTarget } from "./CommitmentTarget";
import { formatSigned, progressOf } from "./display";
import { aggregationLabel } from "./scope";
import { periodLabel } from "./formModel";

/* The "Commitments" slab on the project, subproject, context and tag pages:
   every commitment that reaches this item, its progress, the rules it composes
   and a way to edit or add one. */
export function RelatedCommitments({ kind, id }: { kind: EntityKind; id: number }) {
  const applied = useCommitmentsAppliedTo(kind, id);
  const projects = useAllProjects();
  const tags = useTags();
  const contexts = useContexts();
  const items = applied.data ?? [];
  /* Subprojects are only fetched to name the ones a rule mentions. */
  const wantSubprojects = needsSubprojects(items);
  const subs = useAllSubprojects(wantSubprojects);

  const names = {
    tags: new Map((tags.data ?? []).map((t) => [t.id, t.name])),
    projects: new Map((projects.data ?? []).map((p) => [p.id, p.name])),
    subprojects: new Map(subs.subprojects.map((s) => [s.id, s.name])),
    contexts: new Map((contexts.data ?? []).map((c) => [c.id, c.name])),
  };

  const error = applied.error ?? projects.error;
  const loading = applied.isPending || projects.isPending || (wantSubprojects && subs.isPending);
  const addHref =
    kind === "project" ? urls.createCommitment(id) : `${urls.createCommitment()}?aggregation_type=${kind}&target_id=${id}`;

  return (
    <Disclose id={`${kind}-commitments`} icon={faBullseye} iconClass="text-cyan" title="Commitments" summary={loading ? "…" : items.length}>
      {error ? (
        <ErrorState error={error} onRetry={() => void Promise.all([applied.refetch(), projects.refetch()])} />
      ) : loading ? (
        <Skeleton lines={3} />
      ) : items.length ? (
        <div className="band-list">
          {items.map((c) => (
            <CommitmentCard key={c.id} commitment={c} lines={commitmentRuleLines(c, names)} tagColor={tags.data?.find((t) => t.id === c.target.id)?.color} />
          ))}
        </div>
      ) : (
        <Empty>No commitments apply to this {kind} yet.</Empty>
      )}
      <div className="slab-foot">
        <AppLink className="btn btn--primary" href={addHref}>
          <Icon icon={faPlus} /> Add commitment
        </AppLink>
      </div>
    </Disclose>
  );
}

function CommitmentCard({ commitment: c, lines, tagColor }: { commitment: Commitment; lines: string[]; tagColor?: string | null }) {
  const progress = progressOf(c);
  const time = c.commitment_type === "time";
  const pct = Math.round(progress.percentage);
  const balance = c.balance;
  return (
    <article className="band commit">
      <header className="commit-head">
        <CommitmentTarget c={c} tagColor={tagColor} />
        <span className="commit-kind">({aggregationLabel(c.aggregation_type)})</span>
        {!c.active ? <span className="badge-paused">paused</span> : null}
        <span className="commit-period">{periodLabel(c.period)}</span>
      </header>

      {c.active ? (
        <>
          <p className="commit-figures">
            <span className="commit-actual">{Math.round(progress.actual)}</span>
            <span className="commit-goal">
              / {progress.target}
              {time ? "m" : " sessions"}
            </span>
            <span className="commit-pct">{pct}%</span>
          </p>
          <div className="meter">
            <div className={`meter-fill ${progress.status}`} style={{ width: `${pct}%` }} />
          </div>
          {c.banking_enabled ? (
            <div className="bank-row">
              <div className="bank-cell">
                <span className="bank-label">Bank (reconciled)</span>
                <span className={`bank-value ${balance >= 0 ? "text-green" : "text-red"}`}>{formatSigned(balance, time)}</span>
              </div>
              <div className="bank-cell">
                <span className="bank-label">This period (unbanked)</span>
                <span className={`bank-value ${progress.surplus >= 0 ? "text-green" : "text-red"}`}>{formatSigned(progress.surplus, time)}</span>
              </div>
            </div>
          ) : null}
          <CommitmentRecord commitmentId={c.id} period={c.period} />
        </>
      ) : null}

      {lines.length ? (
        <div className="commit-rules">
          {lines.map((line) => (
            <p key={line} className="commit-rule-line">
              {line}
            </p>
          ))}
        </div>
      ) : null}

      <div className="commit-foot">
        <AppLink className="btn btn--ghost" href={urls.updateCommitment(c.id)}>
          <Icon icon={faPen} /> Edit commitment
        </AppLink>
      </div>
    </article>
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
