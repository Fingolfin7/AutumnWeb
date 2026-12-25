import { act, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { keys } from "@/api/keys";
import { EMPTY_BOOTSTRAP } from "@/bootstrap";
import { ActiveContextProvider, useActiveContext } from "./context";
import { ToastProvider } from "./toasts";

afterEach(() => Object.assign(EMPTY_BOOTSTRAP, { contexts: [], active_context_id: null }));

it("follows contexts created, renamed and deleted since the page opened", async () => {
  Object.assign(EMPTY_BOOTSTRAP, { contexts: [{ id: 1, name: "Work" }, { id: 2, name: "Study" }], active_context_id: 2 });
  const client = new QueryClient();
  /* Saved on the device by an earlier visit: older than what the page came with. */
  client.setQueryData(keys.contexts(), [{ id: 1, name: "Old" }], { updatedAt: Date.now() - 60_000 });
  const Switcher = () => {
    const { contexts, contextId } = useActiveContext();
    return <p>{contexts.map((context) => context.name).join()} active {String(contextId)}</p>;
  };
  render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <ActiveContextProvider><Switcher /></ActiveContextProvider>
      </ToastProvider>
    </QueryClientProvider>,
  );
  expect(screen.getByText("Work,Study active 2")).toBeInTheDocument();
  await act(async () => {
    client.setQueryData(keys.contexts(), [{ id: 1, name: "Office" }, { id: 3, name: "Home" }], { updatedAt: Date.now() + 1000 });
  });
  expect(await screen.findByText("Office,Home active null")).toBeInTheDocument();
});
