import { fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router";
import { ToastProvider } from "@/app/toasts";
import { EMPTY_BOOTSTRAP } from "@/bootstrap";
import { toDateTimeLocal } from "@/lib/format";
import StartTimerPage from "./StartTimerPage";

const api = vi.hoisted(() => ({ GET: vi.fn(), POST: vi.fn() }));
vi.mock("@/api/client", () => ({ api, unwrap: (answer: unknown) => answer }));
vi.mock("@/app/context", () => ({ useActiveContext: () => ({}) }));

afterEach(() => {
  EMPTY_BOOTSTRAP.profile.timezone = "UTC";
});

const renderPage = () => {
  api.GET.mockImplementation(async (path: string) =>
    path === "/api/v2/projects/" ? { projects: [{ id: 3, name: "Piano Practice" }], total: 1 } : { subprojects: [], sessions: [] },
  );
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <ToastProvider>
        <MemoryRouter initialEntries={["/start_timer/?project_id=3"]}>
          <Routes>
            <Route path="/start_timer/" element={<StartTimerPage />} />
            <Route path="/timers/" element={<h1>Timers</h1>} />
          </Routes>
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
};

it("says when a start was refused, though the page has already moved on", async () => {
  api.POST.mockRejectedValue(new Error("Project is archived."));
  renderPage();
  await screen.findByText("Piano Practice", { selector: ".start-summary" });
  fireEvent.click(screen.getByRole("button", { name: "Start timer" }));
  expect(screen.getByRole("heading", { name: "Timers" })).toBeInTheDocument();
  expect(await screen.findByText("Couldn't start the timer: Project is archived.")).toBeInTheDocument();
});

it("shows a reminder's time on the profile's clock", () => {
  EMPTY_BOOTSTRAP.profile.timezone = "Pacific/Kiritimati";
  renderPage();
  fireEvent.click(screen.getByRole("radio", { name: "At" }));
  fireEvent.change(screen.getByLabelText("Date and time"), { target: { value: toDateTimeLocal(new Date("2027-03-01T12:00:00Z")) } });
  expect(screen.getByText(/profile timezone/)).toHaveTextContent("Tue 2 Mar, 02:00, Pacific/Kiritimati (profile timezone)");
});

it("survives a duration no date can hold, and won't submit it", async () => {
  renderPage();
  await screen.findByText("Piano Practice", { selector: ".start-summary" });
  fireEvent.click(screen.getByLabelText("Stop this timer automatically"));
  const duration = screen.getByLabelText("Duration");
  fireEvent.change(duration, { target: { value: "999999999999999" } });
  expect(duration).toBeInvalid();
  expect(within(screen.getByRole("figure")).getByRole("status")).toHaveTextContent("The timer runs until you stop it.");
});
