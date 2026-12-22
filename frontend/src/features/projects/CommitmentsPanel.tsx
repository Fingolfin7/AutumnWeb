import { faBullseye, faPlus } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { Disclose } from "@/components/Disclose";
import { AppLink, urls } from "@/app/links";
import { useAllProjects, useContexts, useTags } from "@/api/meta";
import type { Commitment } from "@/api/types";
import { CommitmentHead, CommitmentProgress, useCommitmentHue } from "@/features/commitments/CommitmentProgress";
import { useRecentPeriods, useSubprojectNames } from "./api";
import {
  commitmentRuleLines,
  unnamedSubprojectIds,
  type NameLookup,
} from "./logic";

/* The commitments that apply to a project or subproject
   (partials/commitments_panel.html). Callers filter; this shows. */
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
  const hue = useCommitmentHue();

  return (
    <Disclose id="commitments" icon={faBullseye} iconClass="text-cyan" title="Commitments" summary={commitments.length} className="commitment-section">
      {commitments.length ? (
        <div className="band-list">
          {commitments.map((commitment) => {
            const period = commitment.current_period;
            const rules = commitmentRuleLines(commitment, names);
            return (
              <article className={`band commit ${hue(commitment)}`} key={commitment.id}>
                <CommitmentHead commitment={commitment} status={period.status} />
                {commitment.active ? (
                  <>
                    <CommitmentProgress
                      type={commitment.commitment_type}
                      period={commitment.period}
                      actual={period.accrued}
                      target={period.target}
                      percentage={period.percentage ?? 0}
                      bank={commitment.banking_enabled ? { balance: commitment.balance, surplus: commitment.current_surplus } : null}
                    />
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

                <AppLink className="text-link commit-edit" href={urls.updateCommitment(commitment.id)}>
                  Edit commitment
                </AppLink>
              </article>
            );
          })}
        </div>
      ) : (
        <p className="empty">No commitments apply to this {entityLabel} yet.</p>
      )}

      <div className="slab-foot">
        <AppLink className="btn" href={addUrl}>
          <Icon icon={faPlus} /> Add commitment
        </AppLink>
      </div>
    </Disclose>
  );
}

const PERIOD_NOUN: Record<Commitment["period"], [string, string]> = {
  daily: ["day", "days"],
  weekly: ["week", "weeks"],
  fortnightly: ["fortnight", "fortnights"],
  monthly: ["month", "months"],
  quarterly: ["quarter", "quarters"],
  yearly: ["year", "years"],
};

/* How the commitment has gone lately: "Met 6 of the last 8 weeks", with one
   mark per closed period, oldest on the left. Judged against each period's
   own target, not the bank. Nothing until a period has closed. */
function CommitmentRecord({ commitmentId, period }: { commitmentId: number; period: Commitment["period"] }) {
  const periods = useRecentPeriods(commitmentId).data;
  if (!periods?.length) return null;
  const oldestFirst = [...periods].reverse();
  const met = periods.filter((p) => p.met).length;
  const [one, many] = PERIOD_NOUN[period] ?? ["period", "periods"];
  const label = periods.length === 1 ? `the last ${one}` : `the last ${periods.length} ${many}`;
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
