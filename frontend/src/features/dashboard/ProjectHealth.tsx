import { faHeartbeat } from "@fortawesome/free-solid-svg-icons";
import { Disclose } from "@/components/Disclose";
import { AppLink, urls } from "@/app/links";
import { pluralize } from "@/lib/format";
import type { Dashboard } from "./api";

const TONE = { late: "plan-tone--late", soon: "plan-tone--soon", watch: "plan-tone--calm" } as const;

/* Projects whose plan needs a look: overdue or due within two weeks, past
   their time budget, or a tracked number whose pace won't reach its target in
   time. The server works it out for the active context (core/services/project_health.py).
   Hidden when everything is on course. */
export function ProjectHealth({ items }: { items: Dashboard["project_health"] }) {
  if (!items.length) return null;
  return (
    <Disclose id="home-health" icon={faHeartbeat} iconClass="text-red" title="Project health" summary={pluralize(items.length, "project")}>
      <ul className="health-list">
        {items.map((item) => (
          <li className="health-row" key={item.project.id}>
            <AppLink href={urls.updateProject(item.project.id)} className={TONE[item.severity]}>
              {item.project.name}
            </AppLink>
            <span className="health-why">{item.reasons.join(" · ")}</span>
          </li>
        ))}
      </ul>
    </Disclose>
  );
}
