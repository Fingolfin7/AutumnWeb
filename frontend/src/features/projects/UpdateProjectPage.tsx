import { useMemo, useState, type FormEvent } from "react";
import { useParams } from "react-router";
import { faCheckCircle, faCodeBranch, faPen, faPlus, faSitemap, faTrash } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { Disclose } from "@/components/Disclose";
import { AppLink, urls } from "@/app/links";
import { BackLink } from "@/app/PageHistory";
import { useToast } from "@/app/toasts";
import { formatJournalDuration, formatShortDate } from "@/lib/format";
import type { Project, ProjectDetail } from "@/api/types";
import { useCommitmentsAppliedTo } from "@/features/commitments/api";
import { LastSessionNote } from "@/features/sessions/LastSessionNote";
import { failure, useProject, useUpdateProject, type ProjectInput } from "./api";
import { CommitmentsPanel } from "./CommitmentsPanel";
import { conflictCurrent, splitErrors } from "./forms";
import { STATUS_ORDER, changedFields, type ProjectValues } from "./logic";
import { ProjectBrief } from "./ProjectBrief";
import { PlanFields } from "./PlanFields";
import { ProjectPlan } from "./ProjectPlan";
import { SubprojectItem, orderSubprojects, subprojectSummary } from "./SubprojectItem";
import { planErrors, planPatch, planValues, type PlanValues } from "./plan";
import { ConflictBanner, FormErrors, LoadState, ProjectFields } from "./Parts";

const FIELDS = ["name", "description", "status", "context_id", "tag_ids", "due_date", "estimate_minutes", "metric"];

const toValues = (project: ProjectDetail): ProjectValues => ({
  name: project.name,
  description: project.description,
  status: project.status,
  context_id: project.context?.id ?? null,
  tag_ids: project.tags.map((tag) => tag.id),
});

export default function UpdateProjectPage() {
  const projectId = Number(useParams().projectId);
  const project = useProject(projectId);
  return <LoadState query={project}>{project.data ? <ProjectDetailView key={projectId} project={project.data} /> : null}</LoadState>;
}

function ProjectDetailView({ project }: { project: ProjectDetail }) {
  const toast = useToast();
  const update = useUpdateProject(project.id);
  const related = useCommitmentsAppliedTo("project", project.id).data ?? [];
  /* The project as the form was opened (or last saved/reloaded): the edit is
     diffed against it and the PATCH carries its version (If-Match). */
  const [baseline, setBaseline] = useState(project);
  const [values, setValues] = useState<ProjectValues>(() => toValues(project));
  const [plan, setPlan] = useState<PlanValues>(() => planValues(project));
  const [planProblems, setPlanProblems] = useState<Record<string, string>>({});
  const [conflict, setConflict] = useState<Project | null>(null);
  const errors = splitErrors(conflict ? null : update.error, FIELDS, "name");
  const changedElsewhere = project.version !== baseline.version;
  const [editing, setEditing] = useState(false);

  const reset = (from: ProjectDetail) => {
    setBaseline(from);
    setValues(toValues(from));
    setPlan(planValues(from));
    setPlanProblems({});
    setConflict(null);
    update.reset();
  };

  const cancelEdit = () => {
    reset(project);
    setEditing(false);
  };

  const knownSubprojects = useMemo(() => new Map(project.subprojects.map((sub) => [sub.id, sub.name] as const)), [project.subprojects]);

  const save = (patch: Partial<ProjectInput>, version: number | undefined) => {
    update.mutate(
      { patch, version },
      {
        onSuccess: (saved) => {
          setBaseline((current) => ({ ...current, ...saved }));
          setConflict(null);
          setValues((current) => ({ ...current, name: saved.name }));
          setEditing(false);
          /* The server words it (core/services/celebrations.py), the same as
             the CLI and MCP see. */
          if (saved.celebration) {
            toast.success(saved.celebration.message, { celebration: "completion" });
          } else {
            toast.success("Project updated successfully");
          }
        },
        onError: (error) => {
          const current = conflictCurrent<Project>(error);
          if (current) setConflict(current);
          else if (splitErrors(error, FIELDS, "name").general.length) toast.error(failure("save the project", error));
        },
      },
    );
  };

  const changes = (): Partial<ProjectInput> => ({
    ...changedFields(toValues(baseline), { ...values, name: values.name.trim() }),
    ...planPatch(planValues(baseline), plan),
  });

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    const problems = planErrors(plan);
    setPlanProblems(problems);
    if (Object.keys(problems).length) return;
    const patch = changes();
    if (!Object.keys(patch).length) {
      toast.info("Nothing to save.");
      return;
    }
    save(patch, baseline.version);
  };

  const average = project.session_count > 0 ? project.total_minutes / project.session_count : 0;
  const status = STATUS_ORDER.find((option) => option.status === project.status)?.label ?? project.status;

  return (
    <>
      <BackLink fallback={urls.projects()} />
      <header className="desk-head project-head">
        <div className="project-head-title">
          <p className="page-eyebrow">
            {[project.context?.name, status, `since ${formatShortDate(project.start_date)}`].filter(Boolean).join(" · ")}
          </p>
          <h1 className="page-title text-red">{project.name}</h1>
        </div>
        <button
          className={`btn ${editing ? "btn--quiet" : "btn--ghost"}`}
          type="button"
          aria-expanded={editing}
          aria-controls="project-edit"
          onClick={() => (editing ? cancelEdit() : setEditing(true))}
        >
          {editing ? "Cancel" : (
            <>
              <Icon icon={faPen} /> Edit
            </>
          )}
        </button>
      </header>

      {conflict || changedElsewhere ? (
        <ConflictBanner
          noun="project"
          outcome={conflict ? "Your changes were not saved." : undefined}
          onLoadLatest={() => reset(conflict ? { ...project, ...conflict } : project)}
          onSaveAnyway={conflict ? () => save(changes(), conflict.version) : undefined}
          busy={update.isPending}
        />
      ) : null}

      {editing ? (
        <form className="fields" id="project-edit" onSubmit={onSubmit}>
          <FormErrors errors={errors} />
          <section className="slab slab-pad">
            <ProjectFields values={values} onChange={setValues} errors={errors} showStatus />
            <h2 className="form-section-title">Plan</h2>
            <PlanFields values={plan} onChange={setPlan} errors={{ ...errors.fields, ...planProblems }} />
            <div className="form-actions">
              <button className="btn btn--primary" type="submit" id="update-project" disabled={update.isPending}>
                <Icon icon={faCheckCircle} /> Save changes
              </button>
              <button className="btn btn--quiet" type="button" onClick={cancelEdit}>
                Cancel
              </button>
              <AppLink className="btn btn--ghost btn--spacer" href={urls.deleteProject(project.id)}>
                <Icon icon={faTrash} /> Delete project
              </AppLink>
            </div>
          </section>
        </form>
      ) : (
        <ProjectBrief project={project} onEdit={() => setEditing(true)} />
      )}

      <ProjectPlan project={project} onEdit={() => setEditing(true)} />

      <section className="stat-strip project-stats" aria-label="Project totals">
        <div className="stat">
          <p className="stat-label">Total time</p>
          <p className="stat-value text-green">{formatJournalDuration(project.total_minutes)}</p>
        </div>
        <div className="stat">
          <p className="stat-label">Sessions</p>
          <p className="stat-value">{project.session_count}</p>
        </div>
        <div className="stat">
          <p className="stat-label">Average session</p>
          <p className="stat-value text-green">{formatJournalDuration(average)}</p>
        </div>
        <div className="stat">
          <p className="stat-label">Last worked</p>
          <p className="stat-value text-cyan">{project.last_activity ? formatShortDate(project.last_activity) : "Not yet"}</p>
        </div>
      </section>

      <LastSessionNote projectId={project.id} />

      <CommitmentsPanel
        commitments={related}
        addUrl={urls.createCommitment(project.id)}
        entityLabel="project"
        knownSubprojects={knownSubprojects}
      />

      <Disclose id="project-subprojects" icon={faSitemap} iconClass="text-blue" title="Subprojects" summary={subprojectSummary(project.subprojects)}>
        {project.subprojects.length ? (
          <ul className="band-list">
            {orderSubprojects(project.subprojects).map((sub) => (
              <SubprojectItem key={sub.id} sub={sub} />
            ))}
          </ul>
        ) : (
          <p className="empty">No subprojects yet.</p>
        )}

        <div className="slab-foot action-row">
          <AppLink className="btn btn--primary" href={urls.createSubproject(project.id)}>
            <Icon icon={faPlus} /> New subproject
          </AppLink>
          {project.subprojects.length ? (
            <AppLink className="btn btn--ghost" href={urls.mergeSubprojects(project.id)}>
              <Icon icon={faCodeBranch} /> Merge
            </AppLink>
          ) : null}
        </div>
      </Disclose>
    </>
  );
}
