import { useMutation } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { useInvalidate } from "@/api/sync";
import { useContexts, useTags } from "@/api/meta";

/* Contexts and tags have no single-record read in API v2, so a detail page
   finds its record in the (cached, shared) list. An id that a fresh list lacks
   was deleted elsewhere, or never yours. */
export function useContextById(id: number) {
  const query = useContexts();
  return { query, item: query.data?.find((context) => context.id === id) };
}

export function useTagById(id: number) {
  const query = useTags();
  return { query, item: query.data?.find((tag) => tag.id === id) };
}

/* Context and tag lists feed pickers, filters and the commitment form, and a
   rename changes what commitments and projects show, so every write
   refreshes the whole "meta" family here and in other tabs. The header's
   context switcher is seeded from the bootstrap blob and is not part of
   this. */
export function useCreateContext() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (body: { name: string; description: string | null }) =>
      unwrap(api.POST("/api/v2/contexts/", { body })),
    onSuccess: () => invalidate("meta"),
  });
}

export function useUpdateContext(id: number) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (body: { name: string; description: string | null }) =>
      unwrap(api.PATCH("/api/v2/contexts/{context_id}", { params: { path: { context_id: id } }, body })),
    onSuccess: () => invalidate("meta", "commitments"),
  });
}

export function useDeleteContext() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (id: number) => unwrap(api.DELETE("/api/v2/contexts/{context_id}", { params: { path: { context_id: id } } })),
    onSuccess: () => invalidate("meta", "commitments", "sessions"),
  });
}

export function useCreateTag() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (body: { name: string; color: string | null }) => unwrap(api.POST("/api/v2/tags/", { body })),
    onSuccess: () => invalidate("meta"),
  });
}

export function useUpdateTag(id: number) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (body: { name: string; color: string | null }) =>
      unwrap(api.PATCH("/api/v2/tags/{tag_id}", { params: { path: { tag_id: id } }, body })),
    onSuccess: () => invalidate("meta", "commitments"),
  });
}

export function useDeleteTag() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: (id: number) => unwrap(api.DELETE("/api/v2/tags/{tag_id}", { params: { path: { tag_id: id } } })),
    onSuccess: () => invalidate("meta", "commitments", "sessions"),
  });
}
