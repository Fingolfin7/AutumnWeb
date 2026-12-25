import { fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { ApiError } from "@/api/errors";
import { ToastProvider } from "@/app/toasts";
import type { Subproject } from "@/api/types";
import { SubprojectItem } from "./SubprojectItem";

const api = vi.hoisted(() => ({ PATCH: vi.fn() }));
vi.mock("@/api/client", () => ({ api, unwrap: (answer: unknown) => answer }));

const sub = { id: 8, version: 1, name: "Scales", completed_at: null, total_minutes: 0, last_activity: null } as Subproject;

it.each([
  ["Scales done.", () => Promise.resolve(sub)],
  ["Couldn't mark it done: Server error.", () => Promise.reject(new Error("Server error."))],
])("after a version conflict it tries again and says: %s", async (message, retry) => {
  api.PATCH.mockReset()
    .mockRejectedValueOnce(new ApiError(409, "version_conflict", "Changed elsewhere.", { current: { ...sub, version: 2 } }))
    .mockImplementationOnce(retry);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ToastProvider>
        <MemoryRouter>
          <SubprojectItem sub={sub} />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
  fireEvent.click(screen.getByRole("button", { name: "Mark Scales done" }));
  expect(await screen.findByText(message)).toBeInTheDocument();
  expect(api.PATCH.mock.calls[1]![1].params.header).toEqual({ "If-Match": 2 });
});
