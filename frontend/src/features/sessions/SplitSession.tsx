import { useId, useState, type FormEvent } from "react";
import { useNavigate } from "react-router";
import { faCut } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { urls } from "@/app/links";
import { useToast } from "@/app/toasts";
import { errorMessage } from "@/api/errors";
import type { Project } from "@/api/types";
import { formatJournalDuration, toDateTimeLocal } from "@/lib/format";
import { useSplitSession, type SessionRow, type SplitInput } from "./api";

/** The middle of the session, to the second, as a datetime-local value. */
export function midpoint(session: Pick<SessionRow, "start" | "end">): string {
  const start = Date.parse(session.start);
  const end = Date.parse(session.end ?? session.start);
  return toDateTimeLocal(new Date(Math.floor((start + (end - start) / 2) / 1000) * 1000).toISOString(), true);
}

/** Minutes either side of a split, or null when the split isn't inside. */
export function halves(session: Pick<SessionRow, "start" | "end">, at: string): [number, number] | null {
  const start = Date.parse(session.start);
  const end = Date.parse(session.end ?? "");
  const split = Date.parse(at);
  if (!Number.isFinite(split) || !(start < split && split < end)) return null;
  return [(split - start) / 60_000, (end - split) / 60_000];
}

/* Split this finished session at a chosen moment, for when one stretch was
   really two things. Either half can go to another project; the note stays
   with the half chosen for it, and a reading goes with the half that ends
   when the session did. */
export function SplitSession({ session, projects, onSplit }: { session: SessionRow; projects: Project[]; onSplit: (first: SessionRow) => void }) {
  const navigate = useNavigate();
  const toast = useToast();
  const split = useSplitSession();
  const id = useId();
  const [at, setAt] = useState(() => midpoint(session));
  const [noteTo, setNoteTo] = useState<SplitInput["note_to"]>("first");
  const [first, setFirst] = useState(session.project.id);
  const [second, setSecond] = useState(session.project.id);
  const instant = at ? new Date(at).toISOString() : "";
  const sizes = halves(session, instant);

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!sizes) return;
    split.mutate(
      { session, at: instant, note_to: noteTo, firstProjectId: first, secondProjectId: second },
      {
        onSuccess: (result) => {
          onSplit(result.first);
          toast.success(`Split into ${formatJournalDuration(sizes[0])} and ${formatJournalDuration(sizes[1])}.`, {
            action: { label: "Open the second half", run: () => navigate(urls.updateSession(result.second.id)) },
          });
        },
        onError: (error) => toast.error(`Couldn't split the session: ${errorMessage(error)}`),
      },
    );
  };

  const options = projects.filter((project) => !project.pending_sync);
  return (
    <details className="slab slab-pad split-session-box">
      <summary className="quiet-link">
        <Icon icon={faCut} /> Split this session
      </summary>
      <form className="fields split-session u-mt-4" onSubmit={onSubmit}>
        <div className="field">
          <label htmlFor={`${id}-at`}>Split at</label>
          <input id={`${id}-at`} type="datetime-local" step={1} value={at} onChange={(e) => setAt(e.target.value)} />
          <p className="muted">
            {sizes ? `${formatJournalDuration(sizes[0])} before, ${formatJournalDuration(sizes[1])} after` : "Choose a moment inside the session."}
          </p>
        </div>
        <div className="split-halves">
          {([["first", "First half", first, setFirst], ["second", "Second half", second, setSecond]] as const).map(([key, label, value, set]) => (
            <div className="field" key={key}>
              <label htmlFor={`${id}-${key}`}>{label} goes to</label>
              <select id={`${id}-${key}`} value={value} onChange={(e) => set(Number(e.target.value))}>
                {options.map((project) => (
                  <option key={project.id} value={project.id}>
                    {project.name}
                  </option>
                ))}
              </select>
            </div>
          ))}
        </div>
        {session.note || session.media?.length ? (
          <div className="field">
            <label htmlFor={`${id}-note`}>The note stays with</label>
            <select id={`${id}-note`} value={noteTo} onChange={(e) => setNoteTo(e.target.value as SplitInput["note_to"])}>
              <option value="first">the first half</option>
              <option value="second">the second half</option>
              <option value="both">{session.media?.length ? "both halves (attachments on first)" : "both halves"}</option>
            </select>
          </div>
        ) : null}
        <div className="form-actions">
          <button className="btn btn--primary btn--spacer" type="submit" disabled={!sizes || split.isPending}>
            <Icon icon={faCut} /> {split.isPending ? "Splitting…" : "Split"}
          </button>
        </div>
      </form>
    </details>
  );
}
