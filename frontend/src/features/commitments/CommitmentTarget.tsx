import { AppLink, urls } from "@/app/links";
import type { Commitment } from "@/api/types";
import { tagStyle } from "@/features/contexts-tags/ui";

const TARGET_LINKS = {
  project: { className: "text-red", href: urls.updateProject },
  subproject: { className: "text-blue", href: urls.updateSubproject },
  context: { className: "text-orange", href: urls.updateContext },
  tag: { className: "tag-chip", href: urls.updateTag },
};

export function CommitmentTarget({ c, tagColor }: { c: Commitment; tagColor?: string | null }) {
  const { className, href } = TARGET_LINKS[c.aggregation_type];
  return (
    <AppLink
      className={`commit-target ${className}`}
      href={href(c.target.id)}
      style={c.aggregation_type === "tag" ? tagStyle(tagColor) : undefined}
    >
      {c.target.name}
    </AppLink>
  );
}
