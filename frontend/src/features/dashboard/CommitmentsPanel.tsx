import { faBullseye } from "@fortawesome/free-solid-svg-icons";
import { Disclose } from "@/components/Disclose";
import { AppLink, urls } from "@/app/links";
import { CommitmentHead, CommitmentProgress, useCommitmentHue } from "@/features/commitments/CommitmentProgress";
import type { DashboardCommitment } from "./api";

/* Active commitments: how far this period has got, what is banked and how the
   last periods went. */
export function CommitmentsPanel({ items }: { items: DashboardCommitment[] }) {
  return (
    <Disclose id="home-commitments" icon={faBullseye} title="Commitments">
      {items.length ? (
        <div className="band-list">
          {items.map((item) => (
            <CommitmentBand key={item.commitment.id} item={item} />
          ))}
        </div>
      ) : (
        <p className="empty">
          No active commitments. <AppLink href={urls.createCommitment()}>Add one</AppLink>.
        </p>
      )}
    </Disclose>
  );
}

function CommitmentBand({ item }: { item: DashboardCommitment }) {
  const { progress, streak, commitment } = item;
  const hue = useCommitmentHue();
  return (
    <article className={`band commit ${hue(commitment)}`}>
      <CommitmentHead commitment={commitment} status={progress.status} />
      <CommitmentProgress
        type={progress.commitment_type}
        period={progress.period}
        actual={progress.actual}
        target={progress.target}
        percentage={progress.percentage}
        bank={commitment.banking_enabled ? { balance: progress.balance, surplus: progress.current_surplus } : null}
      />
      <div className="commit-past">
        <div className="period-strip">
          {streak.periods.map((period) => {
            const state = period.is_current ? "current" : period.saved_by_bank ? "banked" : period.met ? "met" : "missed";
            const title = `${Math.round(period.actual)}/${period.target}, ${{ current: "current period", banked: "covered by the bank", met: "met", missed: "missed" }[state]}`;
            return <span key={period.period_start} className={`period-cell ${state}`} title={title} role="img" aria-label={title} />;
          })}
        </div>
        <span>{streak.current_streak ? `${streak.current_streak} in a row` : "No streak yet"}</span>
      </div>
    </article>
  );
}
