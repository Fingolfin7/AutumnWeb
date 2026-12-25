import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import { EMPTY_BOOTSTRAP } from "@/bootstrap";
import InsightsPage from "./InsightsPage";

const CHAT = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const chat = { id: CHAT, title: "Week", model: "openai:gpt-a", filters: { context: "all" }, messages: [], branched_from: null };
const options = {
  providers: [{ provider: "openai", models: [{ value: "gpt-a", label: "GPT A", reasoning_efforts: [] }] }],
  default_start_date: "2026-03-01",
  default_end_date: "2026-03-08",
};

vi.mock("@/bootstrap", async (actual) => ({
  ...(await actual<object>()),
  bootstrap: () => ({ ...EMPTY_BOOTSTRAP, profile: { ...EMPTY_BOOTSTRAP.profile, insights_access_enabled: true } }),
}));
vi.mock("@/app/context", () => ({ useActiveContext: () => ({ contextId: null }) }));
vi.mock("@/app/toasts", () => ({ useToast: () => ({ success: vi.fn(), error: vi.fn() }) }));
vi.mock("@/api/meta", () => ({ useAllProjects: () => ({}), useTags: () => ({}), useContexts: () => ({}) }));
vi.mock("@/features/search/SavedViewsBar", () => ({ SavedViews: () => null }));
vi.mock("./Sidebar", () => ({ Sidebar: () => null }));
vi.mock("./FilterSheet", () => ({ FilterSheet: () => null }));
vi.mock("./api", () => ({
  useInsightOptions: () => ({ data: options }),
  useInsightChat: () => ({ data: chat }),
  useInsightChats: () => ({}),
  useInsightSelection: () => ({ data: { count: 3 } }),
  useDeleteChat: () => ({}),
  useBranchChat: () => ({}),
}));

afterEach(() => vi.unstubAllGlobals());

it("sends a new session selection with the next question only", async () => {
  const done = `event: done\ndata: ${JSON.stringify({ chat_id: CHAT, content: "Fine." })}\n\n`;
  const fetchMock = vi.fn(async (_url: string, _init: RequestInit) => new Response(done));
  vi.stubGlobal("fetch", fetchMock);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[`/insights/${CHAT}/`]}>
        <Routes>
          <Route path="/insights/:chatId/" element={<InsightsPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const ask = async (question: string) => {
    fireEvent.change(screen.getByPlaceholderText(/Ask a question/), { target: { value: question } });
    fireEvent.click(screen.getByTitle("Send (Enter)"));
    await waitFor(() => expect(screen.getByTitle("Send (Enter)")).toBeInTheDocument());
    return JSON.parse(String(fetchMock.mock.lastCall![1].body)) as Record<string, unknown>;
  };

  fireEvent.click(screen.getByRole("button", { name: "Select sessions" }));
  expect(await ask("First?")).toMatchObject({ message: "First?", context: "all" });
  const second = await ask("Second?");
  expect(second.message).toBe("Second?");
  expect(second).not.toHaveProperty("context");
});
