import { useParams } from "react-router";
import { faExclamationTriangle, faTrash } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { Empty, ErrorState, Skeleton } from "@/components/states";
import { urls } from "@/app/links";
import { BackLink, useFinishForm } from "@/app/PageHistory";
import { useToast } from "@/app/toasts";
import { ApiError, errorMessage } from "@/api/errors";
import { DeskHead } from "@/features/contexts-tags/ui";
import { useCommitment, useDeleteCommitment } from "./api";
import { CommitmentHead, commitmentAmount } from "./CommitmentProgress";
import { dayMonthYear, redirectFor } from "./display";
import { periodLabel } from "./formModel";

/* "Delete commitment?" confirmation (templates/core/delete_commitment.html). */
export default function DeleteCommitmentPage() {
  const id = Number(useParams().commitmentId);
  const finish = useFinishForm();
  const toast = useToast();
  const remove = useDeleteCommitment(id);
  /* Once deleted, stop reading it: the refetch after invalidation would 404. */
  const query = useCommitment(id, !remove.isSuccess);

  if (query.isPending) {
    return (
      <>
        <DeskHead title="Delete commitment?" />
        <section className="slab">
          <Skeleton lines={4} />
        </section>
      </>
    );
  }
  if (query.error instanceof ApiError && query.error.status === 404) {
    return (
      <>
        <DeskHead title="Delete commitment?" />
        <section className="slab slab-pad">
          <Empty>That commitment no longer exists.</Empty>
          <BackLink fallback={urls.home()} />
        </section>
      </>
    );
  }
  if (query.isError) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;

  const c = query.data;
  const confirm = () =>
    remove.mutate(c.version, {
      onSuccess: () => {
        toast.success("Commitment deleted successfully");
        finish(redirectFor(c));
      },
    });

  return (
    <>
      <DeskHead title="Delete commitment?" />
      <section className="slab slab-pad" id={`commitment-${c.id}`}>
        <CommitmentHead commitment={c} />
        <div className="meta-list u-mt-4">
          <div className="meta-row">
            <span className="meta-label">Target</span>
            <span className="meta-value">
              {commitmentAmount(c.commitment_type, c.target_value)}, {periodLabel(c.period).toLowerCase()}
            </span>
          </div>
          <div className="meta-row">
            <span className="meta-label">Banked</span>
            <span className="meta-value">{commitmentAmount(c.commitment_type, c.balance, true)}</span>
          </div>
          <div className="meta-row">
            <span className="meta-label">Tracking since</span>
            <span className="meta-value">{dayMonthYear(c.ledger_start_at)}</span>
          </div>
        </div>
      </section>

      <p className="confirm-warn">
        <Icon icon={faExclamationTriangle} /> This deletes the commitment and its banking history. Your sessions are untouched, but the
        streak and balance are gone for good.
      </p>

      {remove.isError ? (
        <p className="confirm-warn" role="alert">
          {remove.error instanceof ApiError && remove.error.code === "version_conflict"
            ? "This commitment changed somewhere else. Reload the page to see the latest version, then delete it."
            : errorMessage(remove.error)}
        </p>
      ) : null}

      <div className="form-actions">
        <BackLink fallback={urls.home()} />
        <button className="btn btn--stop btn--spacer" type="button" id="delete-commitment" onClick={confirm} disabled={remove.isPending}>
          <Icon icon={faTrash} /> Delete commitment
        </button>
      </div>
    </>
  );
}
