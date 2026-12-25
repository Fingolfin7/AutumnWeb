import type { Commitment } from "@/api/types";

export function needsSubprojects(commitments: Commitment[]): boolean {
  return commitments.some(
    (c) =>
      c.aggregation_type === "subproject" ||
      c.filters.include_subproject_ids.length > 0 ||
      c.filters.exclude_subproject_ids.length > 0,
  );
}

export type EntityKind = "context" | "tag" | "project" | "subproject";

/* Display order: active first, then by scope kind, with the server's (id)
   order breaking ties. */
export function sortCommitments(commitments: Commitment[]): Commitment[] {
  return [...commitments].sort(
    (a, b) => Number(b.active) - Number(a.active) || a.aggregation_type.localeCompare(b.aggregation_type),
  );
}
