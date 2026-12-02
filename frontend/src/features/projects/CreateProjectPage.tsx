import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router";
import { faArrowLeft, faCheckCircle } from "@fortawesome/free-solid-svg-icons";
import { Icon } from "@/components/Icon";
import { AppLink, urls } from "@/app/links";
import { useToast } from "@/app/toasts";
import { useContexts } from "@/api/meta";
import { failure, useCreateProject } from "./api";
import { splitErrors } from "./forms";
import type { ProjectValues } from "./logic";
import { FormErrors, PageHead, ProjectFields } from "./Parts";
import { PlanFields } from "./PlanFields";
import { emptyPlan, planErrors, planPatch, type PlanValues } from "./plan";

const FIELDS = ["name", "description", "context_id", "tag_ids", "status", "due_date", "estimate_minutes", "metric"];

export default function CreateProjectPage() {
  const navigate = useNavigate();
  const toast = useToast();
  const contexts = useContexts();
  const create = useCreateProject();
  const [values, setValues] = useState<ProjectValues>({ name: "", description: "", status: "active", context_id: null, tag_ids: [] });
  const [touchedContext, setTouchedContext] = useState(false);
  const [plan, setPlan] = useState<PlanValues>(emptyPlan);
  const [planProblems, setPlanProblems] = useState<Record<string, string>>({});

  /* New projects default to the user's "General" context, as the old form did. */
  useEffect(() => {
    if (touchedContext) return;
    const general = contexts.data?.find((context) => context.name === "General");
    if (general) setValues((current) => (current.context_id === general.id ? current : { ...current, context_id: general.id }));
  }, [contexts.data, touchedContext]);

  const errors = splitErrors(create.error, FIELDS, "name");

  const onSubmit = (event: FormEvent) => {
    event.preventDefault();
    const problems = planErrors(plan);
    setPlanProblems(problems);
    if (Object.keys(problems).length) return;
    create.mutate(
      { ...values, name: values.name.trim(), ...planPatch(emptyPlan, plan) },
      {
        onSuccess: (result) => {
          if (result === "queued") toast.info(`Saved ${values.name.trim()} on this device. It syncs when Autumn can be reached.`);
          else toast.success("Project created successfully");
          navigate(urls.projects());
        },
        onError: (error) => {
          if (!splitErrors(error, FIELDS, "name").general.length) return;
          toast.error(failure("create the project", error));
        },
      },
    );
  };

  return (
    <>
      <PageHead title="New project" />
      <form className="fields" onSubmit={onSubmit}>
        <FormErrors errors={errors} />
        <section className="slab slab-pad">
          <ProjectFields
            values={values}
            onChange={(next) => {
              if (next.context_id !== values.context_id) setTouchedContext(true);
              setValues(next);
            }}
            errors={errors}
          />
          <h2 className="form-section-title">Plan · optional</h2>
          <PlanFields values={plan} onChange={setPlan} errors={{ ...errors.fields, ...planProblems }} />
        </section>
        <div className="form-actions">
          <AppLink className="btn btn--ghost" href={urls.projects()}>
            <Icon icon={faArrowLeft} /> Back
          </AppLink>
          <button className="btn btn--primary btn--spacer" type="submit" id="create-project" disabled={create.isPending}>
            <Icon icon={faCheckCircle} /> Create project
          </button>
        </div>
      </form>
    </>
  );
}
