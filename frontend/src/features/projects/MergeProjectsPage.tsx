import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router";
import { faArrowLeft, faCodeBranch } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { AppLink, urls } from "@/app/links";
import { useToast } from "@/app/toasts";
import { useAllProjects } from "@/api/meta";
import type { Project } from "@/api/types";
import { formatDurationWords, formatShortDate, pluralize } from "@/lib/format";
import { failure, useMergePreview, useMergeProjects } from "./api";
import { splitErrors } from "./forms";
import { FieldError, FormErrors, LoadState, PageHead } from "./Parts";
import { withUnit } from "./plan";

const FIELDS = ["source_ids", "new_name", "context_id", "plan_source_id"];

/* One line for a project's plan, to choose between two. */
export function planSummary(project: Project): string {
  const parts: string[] = [];
  if (project.due_date) parts.push(`due ${formatShortDate(project.due_date)}`);
  if (project.estimate_minutes) parts.push(`${formatDurationWords(project.estimate_minutes)} budget`);
  const metric = project.metric;
  if (metric) {
    const range = [metric.start_value, metric.target_value].map((v) => (v === null ? "…" : withUnit(v, metric.unit)));
    parts.push(`${metric.name} ${range.join(" → ")}`);
  }
  return parts.join(" · ") || "no plan";
}

export default function MergeProjectsPage() {
  const navigate = useNavigate();
  const toast = useToast();
  const projects = useAllProjects();
  const merge = useMergeProjects();
  const [first, setFirst] = useState("");
  const [second, setSecond] = useState("");
  const [newName, setNewName] = useState("");
  const [contextChoice, setContextChoice] = useState("");
  const [planChoice, setPlanChoice] = useState("");
  const [clientError, setClientError] = useState<string | null>(null);
  const errors = splitErrors(merge.error, FIELDS, "new_name");
  const list = projects.data ?? [];
  const a = list.find((project) => String(project.id) === first);
  const b = list.find((project) => String(project.id) === second);
  const preview = useMergePreview(a?.id, b?.id);
  const info = a && b && a.id !== b.id ? preview.data : undefined;
  const needsContext = !!info?.context_conflict;
  const needsPlan = !!info?.plan_conflicts.length;
  const blocked = !!info?.blockers.length;

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!a || !b) return;
    if (a.id === b.id) {
      setClientError("Cannot merge a project with itself.");
      return;
    }
    if ((needsContext && !contextChoice) || (needsPlan && !planChoice)) {
      setClientError("Choose the merged project's context and plan below first.");
      return;
    }
    setClientError(null);
    merge.mutate(
      {
        source_ids: [a.id, b.id],
        new_name: newName.trim(),
        ...(needsContext ? { context_id: contextChoice === "none" ? null : Number(contextChoice) } : {}),
        ...(needsPlan ? { plan_source_id: Number(planChoice) } : {}),
      },
      {
        onSuccess: (merged) => {
          toast.success(`Successfully merged '${a.name}' and '${b.name}' into '${merged.name}'`);
          navigate(urls.projects());
        },
        onError: (error) => {
          if (splitErrors(error, FIELDS, "new_name").general.length) toast.error(failure("merge the projects", error));
        },
      },
    );
  };

  const pick = (setter: (value: string) => void) => (value: string) => {
    setter(value);
    setContextChoice("");
    setPlanChoice("");
  };

  return (
    <>
      <PageHead title="Merge projects" />
      <LoadState query={projects}>
        <form className="fields" onSubmit={onSubmit}>
          <section className="slab slab-pad">
            <p className="focus-lede">Every session, subproject, reading and tag from both projects ends up under one name. The originals are removed.</p>

            {clientError || errors.general.length ? (
              <div className="u-mt-4">
                <FormErrors errors={{ fields: {}, general: clientError ? [clientError] : errors.general }} />
              </div>
            ) : null}

            <div className="two-up u-mt-4">
              <div className="field">
                <label htmlFor="project1">First project</label>
                <select id="project1" required value={first} onChange={(e) => pick(setFirst)(e.target.value)}>
                  <option value="">Select first project</option>
                  {list.map((project) => (
                    <option key={project.id} value={project.id}>
                      {project.name}
                    </option>
                  ))}
                </select>
              </div>

              <div className="field">
                <label htmlFor="project2">Second project</label>
                <select id="project2" required value={second} onChange={(e) => pick(setSecond)(e.target.value)}>
                  <option value="">Select second project</option>
                  {list.map((project) => (
                    <option key={project.id} value={project.id}>
                      {project.name}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="field">
              <label htmlFor="new_project_name">Name for the merged project</label>
              <input
                id="new_project_name"
                type="text"
                placeholder="Enter name for merged project"
                maxLength={255}
                required
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
              />
              <FieldError message={errors.fields.new_name} />
            </div>

            {a && b && needsContext ? (
              <div className="field">
                <label htmlFor="merge_context">Context</label>
                <select id="merge_context" required value={contextChoice} onChange={(e) => setContextChoice(e.target.value)}>
                  <option value="">They differ. Choose one</option>
                  {[a, b].map((project) =>
                    project.context ? (
                      <option key={project.id} value={project.context.id}>
                        {project.context.name} (from {project.name})
                      </option>
                    ) : (
                      <option key={project.id} value="none">
                        No context (from {project.name})
                      </option>
                    ),
                  )}
                </select>
                <FieldError message={errors.fields.context_id} />
              </div>
            ) : null}

            {a && b && needsPlan ? (
              <div className="field">
                <label htmlFor="merge_plan">Plan</label>
                <select id="merge_plan" required value={planChoice} onChange={(e) => setPlanChoice(e.target.value)}>
                  <option value="">They differ. Choose whose plan to keep</option>
                  {[a, b].map((project) => (
                    <option key={project.id} value={project.id}>
                      {project.name}: {planSummary(project)}
                    </option>
                  ))}
                </select>
                <FieldError message={errors.fields.plan_source_id} />
              </div>
            ) : null}

            {a && b && info ? (
              <div className="merge-preview" aria-live="polite">
                {info.blockers.map((text) => (
                  <p key={text} className="merge-blocker">
                    {text}
                  </p>
                ))}
                <p className="muted">
                  Together {formatDurationWords(a.total_minutes + b.total_minutes)} across {pluralize(info.session_count, "session")},{" "}
                  {pluralize(info.subproject_count, "subproject")}
                  {info.reading_count ? ` and ${pluralize(info.reading_count, "reading")}` : ""}.
                </p>
                {info.tags.length ? <p className="muted">Tags kept: {info.tags.join(", ")}</p> : null}
                {info.renamed_subprojects.length ? (
                  <div className="muted">
                    Subprojects renamed to stay unique
                    <ul>
                      {info.renamed_subprojects.map((row) => (
                        <li key={`${row.project}-${row.name}`}>
                          {row.name} from {row.project} becomes {row.new_name}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </div>
            ) : null}
          </section>

          <div className="form-actions">
            <AppLink className="btn btn--ghost" href={urls.projects()}>
              <Icon icon={faArrowLeft} /> Back
            </AppLink>
            <button className="btn btn--primary btn--spacer" type="submit" disabled={merge.isPending || blocked}>
              <Icon icon={faCodeBranch} /> Merge projects
            </button>
          </div>
        </form>
      </LoadState>
    </>
  );
}
