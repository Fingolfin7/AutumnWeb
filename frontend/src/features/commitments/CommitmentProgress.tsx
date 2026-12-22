import { AppLink, urls } from "@/app/links";
import type { Commitment } from "@/api/types";
import { formatJournalDuration, pluralize } from "@/lib/format";
import { useHue } from "@/lib/hue";

const KIND: Record<string, string> = { subproject: "Subproject", context: "Context", tag: "Tag" };
const STATUS: Record<string, string> = { complete: "Done", approaching: "Nearly there", "on-track": "On track", warning: "Slipping", behind: "Behind" };

const targetHref = (kind: string, id: number) =>
  kind === "project" ? urls.updateProject(id) : kind === "subproject" ? urls.updateSubproject(id) : kind === "context" ? urls.updateContext(id) : urls.updateTag(id);

type Target = Pick<Commitment, "aggregation_type" | "target">;

/** A project's commitment wears the project's colour. */
export function useCommitmentHue() {
  const hue = useHue();
  return ({ aggregation_type: kind, target }: Target) => (kind === "project" ? hue(target.id) : "");
}

export function CommitmentHead({ commitment, status }: { commitment: Target & Pick<Commitment, "active">; status?: string | null }) {
  const { aggregation_type: kind, target } = commitment;
  return (
    <header className="commit-head">
      <AppLink className="commit-target" href={targetHref(kind, target.id)}>
        {target.name}
      </AppLink>
      {KIND[kind] ? <span className="commit-kind">{KIND[kind]}</span> : null}
      {commitment.active === false ? <span className="commit-status is-paused">Paused</span> : status ? <span className={`commit-status ${status}`}>{STATUS[status] ?? status}</span> : null}
    </header>
  );
}

/** "1h 12m" or "3 sessions", signed with a real minus. */
export function commitmentAmount(type: string, value: number, signed = false) {
  const amount = type === "time" ? formatJournalDuration(Math.abs(value)) : pluralize(Math.abs(Math.round(value)), "session");
  return signed ? `${value < 0 ? "−" : "+"}${amount}` : amount;
}

/** How far this period has got, and what is banked. */
export function CommitmentProgress({ type, period, actual, target, percentage, bank }: {
  type: string;
  period: string;
  actual: number;
  target: number;
  percentage: number;
  bank?: { balance: number; surplus: number } | null;
}) {
  const pct = Math.round(percentage);
  return (
    <>
      <div className="meter">
        <div className="meter-fill" style={{ width: `${Math.min(100, pct)}%` }} />
      </div>
      <p className="commit-figures">
        <b>{commitmentAmount(type, actual)}</b> of {commitmentAmount(type, target)}, {period.toLowerCase()} <span className="commit-pct">{pct}%</span>
      </p>
      {bank ? (
        <p className="commit-bank">
          {Math.round(bank.balance) ? `${commitmentAmount(type, bank.balance, true)} banked` : "Nothing banked"}, {commitmentAmount(type, bank.surplus, true)} so far this period
        </p>
      ) : null}
    </>
  );
}
