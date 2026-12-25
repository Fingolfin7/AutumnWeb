import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { keys } from "@/api/keys";
import { useAllSubprojects } from "./api";

const mocks = vi.hoisted(() => ({ GET: vi.fn() }));
vi.mock("@/api/client", () => ({ api: { GET: mocks.GET }, unwrap: (result: unknown) => result }));

it("names every project's subprojects with one request, kept per project", async () => {
  const projects = [1, 2, 3].map((id) => ({ id, name: `P${id}`, subprojects: id === 3 ? [] : [{ id: id * 10, name: `S${id}` }] }));
  mocks.GET.mockResolvedValue({ projects, total: 3 });
  const client = new QueryClient();
  const { result } = renderHook(() => useAllSubprojects(true), {
    wrapper: ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>,
  });
  await waitFor(() => expect(result.current.isPending).toBe(false));
  expect(result.current.subprojects.map((sub) => sub.id)).toEqual([10, 20]);
  expect(client.getQueryData(keys.subprojects(1))).toEqual(projects[0]!.subprojects);
  expect(mocks.GET.mock.calls.map(([path, init]) => [path, init.params.query.include])).toEqual([
    ["/api/v2/projects/", undefined],
    ["/api/v2/projects/", "subprojects"],
  ]);
});
