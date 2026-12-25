import { useMemo } from "react";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { useInvalidate } from "@/api/sync";
import { fetchAllProjects, useAllProjects } from "@/api/meta";
import { sortCommitments, type EntityKind } from "./applies";
import type { Commitment, CommitmentChanges, CommitmentCreate, Subproject } from "@/api/types";

const STALE = 30_000;

/* All the user's commitments, reconciled by the server, with current-period
   progress. Pages pick theirs out of the list (one request, shared). */
export function useCommitments() {
  return useQuery({
    queryKey: keys.commitments(),
    queryFn: async (): Promise<Commitment[]> => (await unwrap(api.GET("/api/v2/commitments/"))).commitments,
    staleTime: STALE,
  });
}

/* The commitments that apply to one context, tag, project or subproject (the
   server decides: GET /commitments/?applies_to=kind:id), in display order. */
export function useCommitmentsAppliedTo(kind: EntityKind, id: number) {
  return useQuery({
    queryKey: [...keys.commitments(), "applies", kind, id] as const,
    enabled: id > 0,
    queryFn: async (): Promise<Commitment[]> =>
      (await unwrap(api.GET("/api/v2/commitments/", { params: { query: { applies_to: `${kind}:${id}` } } }))).commitments,
    select: sortCommitments,
    staleTime: STALE,
  });
}

/* The last closed periods of a commitment, for "met in 6 of the last 8". */
export function useRecentPeriods(commitmentId: number) {
  return useQuery({
    queryKey: [...keys.commitments(), "periods", commitmentId] as const,
    queryFn: async () =>
      (
        await unwrap(
          api.GET("/api/v2/commitments/{commitment_id}/periods/", {
            params: { path: { commitment_id: commitmentId }, query: { limit: 8 } },
          }),
        )
      ).periods,
    staleTime: 60_000,
  });
}

/* Single commitment, read fresh: carries the streak and the version that
   If-Match guards writes with. */
export function useCommitment(id: number, enabled = true) {
  return useQuery({
    queryKey: [...keys.commitments(), "detail", id] as const,
    queryFn: () => unwrap(api.GET("/api/v2/commitments/{commitment_id}", { params: { path: { commitment_id: id } } })),
    staleTime: 0,
    enabled,
  });
}

/* Reads the projects' own lists (the same cache entries useSubprojects fills).
   Those that are missing or stale share one request for every project's. */
export function useAllSubprojects(enabled: boolean) {
  const client = useQueryClient();
  const projects = useAllProjects();
  const list = projects.data ?? [];
  const results = useQueries({
    queries: list.map((project) => ({
      queryKey: keys.subprojects(project.id),
      enabled: enabled && projects.isSuccess,
      staleTime: 5 * 60_000,
      queryFn: async (): Promise<Subproject[]> => {
        const all = await client.fetchQuery({
          queryKey: ["all-subprojects"],
          queryFn: () => fetchAllProjects({ include: "subprojects" }),
          staleTime: 0,
          gcTime: 0,
        });
        return all.find((p) => p.id === project.id)?.subprojects ?? [];
      },
    })),
  });
  const loaded = results.every((r) => r.isSuccess);
  const failed = results.find((r) => r.isError)?.error;
  const data = useMemo(() => results.flatMap((r) => r.data ?? []), [results]);
  return { subprojects: data, isPending: enabled && (projects.isPending || (!loaded && !failed)), error: failed ?? projects.error };
}

export function useCreateCommitment() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (body: CommitmentCreate) => unwrap(api.POST("/api/v2/commitments/", { body })),
    onSuccess: () => invalidate("commitments"),
  });
}

export function useUpdateCommitment(id: number) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ body, version }: { body: CommitmentChanges; version: number }) =>
      unwrap(
        api.PATCH("/api/v2/commitments/{commitment_id}", {
          params: { path: { commitment_id: id }, header: { "If-Match": version } },
          body,
        }),
      ),
    onSuccess: () => invalidate("commitments"),
  });
}

export function useRestartCommitment(id: number) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: ({ keepBalance, changes, version }: { keepBalance: boolean; changes: CommitmentChanges; version: number }) =>
      unwrap(
        api.POST("/api/v2/commitments/{commitment_id}/restart/", {
          params: { path: { commitment_id: id }, header: { "If-Match": version } },
          body: { keep_balance: keepBalance, changes },
        }),
      ),
    onSuccess: () => invalidate("commitments"),
  });
}

export function useDeleteCommitment(id: number) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (version: number) =>
      unwrap(
        api.DELETE("/api/v2/commitments/{commitment_id}", {
          params: { path: { commitment_id: id }, header: { "If-Match": version } },
        }),
      ),
    onSuccess: () => invalidate("commitments"),
  });
}
