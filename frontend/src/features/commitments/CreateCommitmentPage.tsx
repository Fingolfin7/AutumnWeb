import { useParams, useSearchParams } from "react-router";
import { Empty, ErrorState, Skeleton } from "@/components/states";
import { urls } from "@/app/links";
import { BackLink } from "@/app/PageHistory";
import { useAllProjects, useContexts, useTags } from "@/api/meta";
import { DeskHead } from "@/features/contexts-tags/ui";
import { useAllSubprojects } from "./api";
import { CommitmentForm } from "./CommitmentForm";
import { AGGREGATIONS } from "./scope";

/* New commitment. /create_commitment/<projectId>/ starts on that project;
   ?aggregation_type=&target_id= (used by the context and tag pages) starts on
   that item. An id that is not the user's is ignored. */
export default function CreateCommitmentPage() {
  const projectId = Number(useParams().projectId) || null;
  const [params] = useSearchParams();
  const kind = projectId ? "project" : AGGREGATIONS.find((a) => a.value === params.get("aggregation_type"))?.value;
  const targetId = projectId ?? Number(params.get("target_id"));

  const projects = useAllProjects();
  const contexts = useContexts();
  const tags = useTags();
  const subs = useAllSubprojects(kind === "subproject");

  const wanted = kind && { project: projects, context: contexts, tag: tags, subproject: subs }[kind];
  const loading = projects.isPending || wanted?.isPending;
  const error = projects.error ?? wanted?.error;

  if (error) return <ErrorState error={error} />;
  if (loading) {
    return (
      <>
        <DeskHead title="New commitment" />
        <section className="slab">
          <Skeleton lines={5} />
        </section>
      </>
    );
  }

  const items: { id: number }[] | undefined = wanted && ("data" in wanted ? wanted.data : wanted.subprojects);
  const exists = !!items?.some((item) => item.id === targetId);

  if (projectId && !exists) {
    return (
      <>
        <DeskHead title="New commitment" />
        <section className="slab slab-pad">
          <Empty>That project no longer exists.</Empty>
          <BackLink fallback={urls.projects()} />
        </section>
      </>
    );
  }

  return <CommitmentForm prefill={exists && kind ? { aggregation: kind, targetId } : undefined} />;
}
