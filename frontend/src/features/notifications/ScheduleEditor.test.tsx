import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { keys } from "@/api/keys";
import { ScheduleEditor } from "./ScheduleEditor";
import type { Schedule } from "./scheduleForm";

const api = vi.hoisted(() => ({ GET: vi.fn(), PATCH: vi.fn() }));
vi.mock("@/api/client", () => ({ api, unwrap: (answer: unknown) => answer }));
vi.mock("@/app/toasts", () => ({ useToast: () => ({ success: vi.fn() }) }));

const schedule: Schedule = {
  id: 7,
  target: "project",
  target_resource: { id: 3, name: "Reading" },
  subprojects: [{ id: 11, name: "Chapter 2" }],
  message: "Read",
  cadence: "daily",
  timezone: "UTC",
  local_date: "2026-10-15",
  local_time: "21:30:00",
  next_fire_at: null,
  snoozed_until: null,
  active: true,
  version: 4,
};

it("keeps a reminder's subprojects when their list fails to load", async () => {
  api.GET.mockRejectedValue(new Error("Unavailable"));
  api.PATCH.mockResolvedValue(schedule);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <ScheduleEditor schedule={schedule} onSaved={vi.fn()} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  await waitFor(() => expect(client.getQueryState(keys.subprojects(3))?.status).toBe("error"));
  fireEvent.click(screen.getByRole("button", { name: "Save reminder" }));
  await waitFor(() => expect(api.PATCH).toHaveBeenCalled());
  expect(api.PATCH.mock.calls[0]![1].body.subprojects).toEqual([11]);
});
