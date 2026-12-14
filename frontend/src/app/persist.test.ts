import { QueryClient } from "@tanstack/react-query";
import { persistQueryClientRestore } from "@tanstack/react-query-persist-client";
import { afterEach, expect, it, vi } from "vitest";
import { clearPersistedQueries, persistOptions, subscribeToSaves } from "./persist";

vi.mock("@/bootstrap", () => ({ bootstrap: () => ({ user: { id: 7 } }) }));

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  localStorage.clear();
});

it("takes one snapshot after a burst and restores the latest offline data", async () => {
  vi.useFakeTimers();
  const client = new QueryClient();
  const options = persistOptions()!;
  const snapshot = vi.spyOn(client.getQueryCache(), "getAll");
  const stop = subscribeToSaves({ ...options, queryClient: client });
  for (let id = 1; id <= 150; id++) client.setQueryData(["projects", "subprojects", id], [id]);
  client.setQueryData(["reports", "charts"], "not saved");
  vi.advanceTimersByTime(1_900);
  client.setQueryData(["timers"], ["latest"]);
  expect(snapshot).not.toHaveBeenCalled();
  vi.advanceTimersByTime(110);
  expect(snapshot).toHaveBeenCalledTimes(1);
  const restored = new QueryClient();
  await persistQueryClientRestore({ ...options, queryClient: restored });
  expect(restored.getQueryData(["timers"])).toEqual(["latest"]);
  expect(restored.getQueryData(["projects", "subprojects", 150])).toEqual([150]);
  expect(restored.getQueryData(["reports", "charts"])).toBeUndefined();
  client.removeQueries({ queryKey: ["timers"] });
  vi.advanceTimersByTime(2_010);
  const second = new QueryClient();
  await persistQueryClientRestore({ ...options, queryClient: second });
  expect(second.getQueryData(["timers"])).toBeUndefined();
  stop();
  client.clear();
  restored.clear();
  second.clear();
});

it("does not recreate a saved cache after logout with a write pending", () => {
  vi.useFakeTimers();
  const client = new QueryClient();
  const stop = subscribeToSaves({ ...persistOptions()!, queryClient: client });
  client.setQueryData(["sessions"], [1]);
  vi.advanceTimersByTime(2_000);
  clearPersistedQueries();
  vi.advanceTimersByTime(2_010);
  expect(localStorage.getItem("autumn:query-cache:7")).toBeNull();
  stop();
  client.clear();
});
