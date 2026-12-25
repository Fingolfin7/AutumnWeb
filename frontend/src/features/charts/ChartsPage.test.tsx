import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import ChartsPage from "./ChartsPage";

const api = vi.hoisted(() => ({ GET: vi.fn() }));
vi.mock("@/api/client", () => ({ api, unwrap: (answer: unknown) => answer }));
vi.mock("@/app/context", () => ({ useActiveContext: () => ({ contextId: null }) }));
vi.mock("@/app/toasts", () => ({ useToast: () => ({}) }));
vi.mock("./ChartCanvas", () => ({ ChartCanvas: () => <p>The chart</p> }));

it("still draws this period when only the comparison fails to load", async () => {
  api.GET.mockImplementation((path: string, { params }: { params?: { query: { start_date?: string } } } = {}) => {
    if (path !== "/api/v2/reports/charts/") return Promise.resolve({ projects: [], tags: [], contexts: [], total: 0 });
    if (params!.query.start_date !== "2026-10-08") return Promise.reject(new Error("Unavailable"));
    return Promise.resolve(Object.assign([{ date: "2026-10-09", hours: 2 }], { response: { headers: new Headers() } }));
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/charts/?chart_type=calendar&start_date=2026-10-08&end_date=2026-10-14&compare=on"]}>
        <ChartsPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByText("Couldn't load the comparison: Unavailable")).toBeInTheDocument();
  expect(screen.getByText("The chart")).toBeInTheDocument();
  expect(screen.queryByText(/Nothing to chart/)).toBeNull();
});
