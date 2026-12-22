import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ProjectCombobox } from "./ProjectCombobox";

const projects = [{ id: 1, name: "Piano", status: "active" }];
vi.mock("@/api/meta", () => ({ useAllProjects: () => ({ data: projects }), useQueuedOps: () => [], withPendingProjects: (list: unknown[]) => list }));

afterEach(() => vi.useRealTimers());

it("stays open when it is clicked right after losing focus", () => {
  vi.useFakeTimers();
  render(<ProjectCombobox id="project" value={null} onChange={vi.fn()} />);
  const input = screen.getByRole("combobox");
  fireEvent.blur(input);
  fireEvent.mouseDown(input);
  act(() => vi.advanceTimersByTime(500));
  expect(screen.getByRole("listbox")).toBeInTheDocument();
});

it("chooses the clicked project, and closes when focus leaves", async () => {
  const user = userEvent.setup();
  const onChange = vi.fn();
  render(<ProjectCombobox id="project" value={null} onChange={onChange} />);
  await user.click(screen.getByRole("combobox"));
  await user.click(screen.getByText("Piano"));
  expect(onChange).toHaveBeenCalledWith(projects[0], "Piano");
  await user.click(screen.getByRole("combobox"));
  expect(screen.getByRole("listbox")).toBeInTheDocument();
  await user.tab();
  expect(screen.queryByRole("listbox")).toBeNull();
});
