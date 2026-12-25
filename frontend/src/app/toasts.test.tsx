import { act, render, screen } from "@testing-library/react";
import { ToastProvider, useToast } from "./toasts";

it("lets each toast run out on its own clock", () => {
  vi.useFakeTimers();
  let toast!: ReturnType<typeof useToast>;
  const Page = () => {
    toast = useToast();
    return null;
  };
  render(<ToastProvider><Page /></ToastProvider>);
  act(() => toast.success("First"));
  act(() => vi.advanceTimersByTime(3000));
  act(() => toast.success("Second"));
  act(() => vi.advanceTimersByTime(1000));
  expect(screen.queryByText("First")).toBeNull();
  expect(screen.getByText("Second")).toBeInTheDocument();
  vi.useRealTimers();
});
