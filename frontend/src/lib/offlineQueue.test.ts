import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  dependentsOf,
  describeOp,
  discard,
  enqueue,
  flushQueue,
  hasUnsavedChanges,
  overlayTimers,
  queuedOps,
  resetQueueForTests,
  type QueuedStart,
} from "./offlineQueue";
import { resetUnsentStopsForTests, unsentStops } from "./unsentStops";

type Call = { url: string; body: Record<string, unknown> };

function server(handler: (call: Call) => { status: number; body?: unknown } | "offline") {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      const call = { url, body: (init.body ? JSON.parse(String(init.body)) : null) as Record<string, unknown> };
      calls.push(call);
      const result = handler(call);
      if (result === "offline") throw new TypeError("Failed to fetch");
      return new Response(JSON.stringify(result.body ?? {}), { status: result.status });
    }),
  );
  return calls;
}

const start = (uuid: string, projectName = "Gym") =>
  enqueue({
    kind: "start",
    uuid,
    body: { project_id: 3, start: "2026-10-14T07:00:00+02:00", uuid },
    display: { projectName, subprojects: [] },
  });

beforeEach(() => {
  window.localStorage.clear();
  resetQueueForTests();
  resetUnsentStopsForTests();
});
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.useRealTimers(); });

describe("offline queue", () => {
  it("replays a start then its stop, resolving the stop through the new id", async () => {
    start("u-1");
    enqueue({ kind: "stop", target: { uuid: "u-1" }, end: "2026-10-14T08:00:00+02:00", note: "Squats" });
    const calls = server((call) => (call.url === "/api/v2/timers/" ? { status: 201, body: { id: 41 } } : { status: 200, body: { id: 41 } }));

    const report = await flushQueue();

    expect(calls.map((c) => c.url)).toEqual(["/api/v2/timers/", "/api/v2/timers/41/stop/"]);
    expect(calls[0]!.body).toMatchObject({ uuid: "u-1", start: "2026-10-14T07:00:00+02:00" });
    expect(calls[1]!.body).toEqual({ end: "2026-10-14T08:00:00+02:00", note: "Squats" });
    expect(report).toMatchObject({ synced: 2, remaining: 0 });
    expect(queuedOps()).toEqual([]);
  });

  it("drops and reports a start the server rejects, and its stop with it", async () => {
    start("u-1");
    enqueue({ kind: "stop", target: { uuid: "u-1" }, end: "2026-10-14T08:00:00+02:00" });
    const calls = server(() => ({ status: 400, body: { error: { code: "invalid", message: "Project is archived." } } }));
    const report = await flushQueue();
    expect(calls).toHaveLength(1);
    expect(report.dropped.map((d) => d.message)).toEqual(["Project is archived."]);
    expect(queuedOps()).toEqual([]);
  });

  it("quietly drops a stop for a timer already stopped elsewhere", async () => {
    enqueue({ kind: "stop", target: { id: 9 }, end: "2026-10-14T08:00:00+02:00" });
    server(() => ({ status: 404 }));
    const report = await flushQueue();
    expect(report.dropped).toEqual([]);
    expect(queuedOps()).toEqual([]);
  });

  it("keeps the note and reading a late or refused stop couldn't save", async () => {
    enqueue({ kind: "stop", target: { id: 9 }, end: "2026-10-14T08:00:00+02:00", note: "Hill repeats", reading: 5.2, display: { projectName: "Run" } });
    server(() => ({
      status: 409,
      body: { error: { code: "already_stopped", message: "Already stopped.", details: { unsaved: { note: "Hill repeats", reading: 5.2 } } } },
    }));
    expect(await flushQueue()).toMatchObject({ kept: 1, dropped: [] });
    expect(unsentStops()).toEqual([expect.objectContaining({ sessionId: 9, project: "Run", note: "Hill repeats", reading: 5.2 })]);

    // A stop whose start the server refused keeps what it carried, with no session to add it to.
    start("u-2");
    enqueue({ kind: "stop", target: { uuid: "u-2" }, end: "2026-10-14T08:00:00+02:00", note: "Bench" });
    server(() => ({ status: 400, body: { error: { code: "invalid", message: "Project is archived." } } }));
    expect((await flushQueue()).kept).toBe(1);
    expect(unsentStops()[1]).toMatchObject({ sessionId: null, note: "Bench" });
  });

  it("still ends the timer when the server refuses part of what its stop carried", async () => {
    const end = "2026-10-14T08:00:00+02:00";
    const stop = { kind: "stop", target: { id: 9 }, end, note: "Hill repeats", display: { projectName: "Run" } } as const;
    enqueue({ ...stop, reading: 5.2, subproject_allocations: [{ subproject_id: 7, allocation_bp: 4000 }, { subproject_id: 8, allocation_bp: 6000 }] });
    const refuse = (field: string) => ({ status: 400, body: { error: { code: "validation_error", message: "Invalid input.", details: { [field]: ["No."] } } } });
    const calls = server(({ url, body }) => {
      if (url === "/api/v2/sessions/9") return { status: 200, body: { project: { id: 3 } } };
      if (url === "/api/v2/projects/3/subprojects/") return { status: 200, body: { subprojects: [{ id: 7 }] } };
      if ("reading" in body) return refuse("reading");
      return (body.subproject_allocations as unknown[]).length > 1 ? refuse("subproject_ids") : { status: 200, body: { id: 9 } };
    });

    const report = await flushQueue();

    expect(calls.at(-1)!.body).toEqual({ end, note: "Hill repeats", subproject_allocations: [{ subproject_id: 7, allocation_bp: 4000 }] });
    expect(report).toMatchObject({ synced: 1, dropped: [], kept: 1, remaining: 0 });
    expect(report.unassigned).toHaveLength(1);
    expect(unsentStops()).toEqual([expect.objectContaining({ sessionId: 9, reading: 5.2, note: undefined })]);

    // The end itself refused: reported once, never sent again.
    enqueue({ ...stop });
    const refused = server(() => refuse("end"));
    expect(await flushQueue()).toMatchObject({ kept: 1, remaining: 0, dropped: [{ message: "end: No." }] });
    expect(refused).toHaveLength(1);
    expect(unsentStops()[1]).toMatchObject({ sessionId: 9, note: "Hill repeats" });
  });

  it("cancelling a queued start removes its stop too", () => {
    start("u-1");
    enqueue({ kind: "stop", target: { uuid: "u-1" }, end: "2026-10-14T08:00:00+02:00" });
    discard("u-1");
    expect(queuedOps()).toEqual([]);
  });

  it("overlays queued starts and hides queued stops", () => {
    start("u-new", "Reading");
    enqueue({ kind: "stop", target: { id: 5 }, end: "2026-10-14T08:00:00+02:00" });
    const serverTimers = [
      { id: 5, uuid: "a" },
      { id: 6, uuid: "b" },
    ];
    const merged = overlayTimers(serverTimers, (op: QueuedStart) => ({ id: -1, uuid: op.uuid }));
    expect(merged).toEqual([
      { id: 6, uuid: "b" },
      { id: -1, uuid: "u-new" },
    ]);
  });

  it("doesn't duplicate a start the server already has", () => {
    start("u-1");
    const merged = overlayTimers([{ id: 7, uuid: "u-1" }], (op: QueuedStart) => ({ id: -1, uuid: op.uuid }));
    expect(merged).toEqual([{ id: 7, uuid: "u-1" }]);
  });
});

describe("queue reliability", () => {
  it.each([408, 429, 500, 502, 503, 504, 599, 401, 403])("retains a start and stop after HTTP %i and later replays both", async (status) => {
    start("retry");
    enqueue({ kind: "stop", target: { uuid: "retry" }, end: "2026-10-14T08:00:00Z" });
    const failed = server(() => ({ status }));
    expect(await flushQueue()).toMatchObject({ synced: 0, remaining: 2, dropped: [] });
    expect(failed).toHaveLength(1);
    const recovered = server(() => ({ status: 200, body: { id: 42 } }));
    expect(await flushQueue()).toMatchObject({ synced: 2, remaining: 0 });
    expect(recovered[1]!.url).toBe("/api/v2/timers/42/stop/");
  });

  it.each(["60", "Wed, 14 Oct 2026 07:01:00 GMT"])("honors Retry-After %s", async (header) => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-10-14T07:00:00Z"));
    start("rate-limited");
    const fetch = vi.fn().mockResolvedValueOnce(new Response("{}", { status: 429, headers: { "Retry-After": header } }))
      .mockResolvedValue(new Response('{"id":42}', { status: 201 }));
    vi.stubGlobal("fetch", fetch);
    await flushQueue();
    vi.advanceTimersByTime(59_000);
    expect((await flushQueue()).remaining).toBe(1);
    expect(fetch).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(1_000);
    expect((await flushQueue()).remaining).toBe(0);
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("keeps memory-only operations through flushes and storage events, then syncs", async () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new DOMException("Full", "QuotaExceededError"); });
    start("memory");
    enqueue({ kind: "stop", target: { uuid: "memory" }, end: "2026-10-14T08:00:00Z" });
    expect(hasUnsavedChanges()).toBe(true);
    server(() => "offline");
    expect((await flushQueue()).remaining).toBe(2);
    window.dispatchEvent(new StorageEvent("storage", { key: null }));
    expect(queuedOps()).toHaveLength(2);
    const calls = server(() => ({ status: 200, body: { id: 42 } }));
    expect(await flushQueue()).toMatchObject({ synced: 2, remaining: 0 });
    expect(calls[1]!.url).toBe("/api/v2/timers/42/stop/");
    expect(hasUnsavedChanges()).toBe(false);
  });

  it("persists memory-only changes when storage recovers", async () => {
    const storage = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("Unavailable"); });
    start("recover");
    expect(hasUnsavedChanges()).toBe(true);
    storage.mockRestore();
    server(() => "offline");
    await flushQueue();
    expect(hasUnsavedChanges()).toBe(false);
    resetQueueForTests();
    expect(queuedOps()).toHaveLength(1);
  });

  it("migrates a saved legacy queue including start-to-stop mappings", async () => {
    window.localStorage.setItem("autumn:offline-queue:0", JSON.stringify({
      ops: [{ kind: "stop", key: "old-stop", queuedAt: "2026-10-14T08:00:00Z", target: { uuid: "old-start" }, end: "2026-10-14T08:00:00Z" }],
      synced: { "old-start": 42 },
    }));
    expect(queuedOps()).toHaveLength(1);
    expect(window.localStorage.getItem("autumn:offline-queue:0")).toBeNull();
    resetQueueForTests();
    const calls = server(() => ({ status: 200 }));
    await flushQueue();
    expect(calls[0]!.url).toBe("/api/v2/timers/42/stop/");
  });

  it("preserves two tabs' additions before either receives a storage event", async () => {
    // Independent module instances model tab-local caches over shared storage.
    vi.resetModules();
    const otherTab = await import("./offlineQueue");
    expect(queuedOps()).toEqual([]);
    expect(otherTab.queuedOps()).toEqual([]);
    start("first-tab");
    otherTab.enqueue({ kind: "start", uuid: "second-tab", body: { project_id: 3, start: "2026-10-14T07:00:00Z", uuid: "second-tab" }, display: { projectName: "Reading", subprojects: [] } });
    resetQueueForTests();
    expect(queuedOps().map((op) => op.kind === "start" && op.uuid).sort()).toEqual(["first-tab", "second-tab"]);
    otherTab.resetQueueForTests();
  });

  it("does not erase another tab's enqueue while a request is in flight", async () => {
    vi.resetModules();
    const otherTab = await import("./offlineQueue");
    start("in-flight");
    let finish!: (response: Response) => void;
    vi.stubGlobal("fetch", vi.fn().mockImplementationOnce(() => new Promise<Response>((resolve) => { finish = resolve; }))
      .mockRejectedValue(new TypeError("offline")));
    const flushing = flushQueue();
    otherTab.enqueue({ kind: "stop", target: { id: 99 }, end: "2026-10-14T08:00:00Z" });
    finish(new Response('{"id":42}', { status: 201 }));
    expect(await flushing).toMatchObject({ synced: 1, remaining: 1 });
    resetQueueForTests();
    expect(queuedOps()[0]).toMatchObject({ kind: "stop", target: { id: 99 } });
    otherTab.resetQueueForTests();
  });
});

it("does not replay migrated operations repeatedly when storage is full", async () => {
  window.localStorage.setItem("autumn:offline-queue:0", JSON.stringify({ ops: [{ kind: "start", key: "legacy-start", uuid: "legacy", queuedAt: "2026-10-14T07:00:00Z", body: { project_id: 3, start: "2026-10-14T07:00:00Z", uuid: "legacy" }, display: { projectName: "Gym", subprojects: [] } }], synced: {} }));
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => { throw new Error("Full"); });
  const calls = server(() => ({ status: 201, body: { id: 42 } }));
  expect(await flushQueue()).toMatchObject({ synced: 1, remaining: 0 });
  expect(calls).toHaveLength(1);
  expect((await flushQueue()).synced).toBe(0);
});

describe("ops that use what earlier ops create", () => {
  const P = -11;
  const S = -12;
  /* At the gym: a new project and subproject, a timer on them, a past session. */
  const story = () => {
    enqueue({ kind: "project", tempId: P, body: { name: "Bouldering", description: "", status: "active", context_id: null, tag_ids: [] }, display: { context: null, tags: [] } });
    enqueue({ kind: "subproject", tempId: S, project_id: P, body: { name: "Overhang", description: "" }, display: { projectName: "Bouldering" } });
    enqueue({ kind: "start", uuid: "t-1", body: { project_id: P, subproject_ids: [S], start: "2026-11-14T18:00:00Z", uuid: "t-1" }, display: { projectName: "Bouldering", subprojects: [{ id: S, name: "Overhang" }] } });
    enqueue({ kind: "stop", target: { uuid: "t-1" }, end: "2026-11-14T19:00:00Z", note: "Sent the blue.", subproject_allocations: [{ subproject_id: S, allocation_bp: 10000 }] });
    enqueue({ kind: "session", body: { uuid: "s-1", project_id: P, start: "2026-11-14T16:00:00Z", end: "2026-11-14T16:30:00Z", subproject_ids: [S] }, display: { projectName: "Bouldering" } });
  };
  const taken = (what: string) => ({ status: 409, body: { error: { code: "conflict", message: `${what} name already exists` } } });
  /* Keeps what it is sent; names are unique like the real one's. */
  const fakeServer = () => {
    const projects = [{ id: 1, name: "Reading" }];
    const subs: { id: number; name: string; project: number }[] = [];
    const calls = server(({ url, body }) => {
      const parent = Number(url.match(/^\/api\/v2\/projects\/(\d+)\/subprojects\/$/)?.[1]);
      if (url === "/api/v2/projects/") {
        if (projects.some((p) => p.name === body.name)) return taken("Project");
        projects.push({ id: 50 + projects.length, name: String(body.name) });
        return { status: 201, body: projects.at(-1) };
      }
      if (url.startsWith("/api/v2/projects/?")) return { status: 200, body: { projects } };
      if (parent && !body) return { status: 200, body: { subprojects: subs.filter((s) => s.project === parent) } };
      if (parent) {
        if (subs.some((s) => s.name === body.name && s.project === parent)) return taken("Subproject");
        subs.push({ id: 70 + subs.length, name: String(body.name), project: parent });
        return { status: 201, body: subs.at(-1) };
      }
      return { status: 201, body: { id: 90 } };
    });
    return { calls, projects, subs };
  };

  it("replays the chain in order, rewriting temporary ids to the server's", async () => {
    story();
    const { calls } = fakeServer();
    expect(await flushQueue()).toMatchObject({ synced: 5, remaining: 0, dropped: [] });
    expect(calls.map((c) => [c.url, c.body])).toEqual([
      ["/api/v2/projects/", { name: "Bouldering", description: "", status: "active", context_id: null, tag_ids: [] }],
      ["/api/v2/projects/51/subprojects/", { name: "Overhang", description: "" }],
      ["/api/v2/timers/", { project_id: 51, subproject_ids: [70], start: "2026-11-14T18:00:00Z", uuid: "t-1" }],
      ["/api/v2/timers/90/stop/", { end: "2026-11-14T19:00:00Z", note: "Sent the blue.", subproject_allocations: [{ subproject_id: 70, allocation_bp: 10000 }] }],
      ["/api/v2/sessions/", { uuid: "s-1", project_id: 51, start: "2026-11-14T16:00:00Z", end: "2026-11-14T16:30:00Z", subproject_ids: [70] }],
    ]);
    expect(queuedOps()).toEqual([]);
  });

  it("creates nothing twice when a replay repeats after a lost answer, in a reloaded tab", async () => {
    story();
    const { projects, subs } = fakeServer();
    const real = vi.mocked(fetch).getMockImplementation()!;
    /* The subproject reaches the server but its answer is lost. */
    let n = 0;
    vi.mocked(fetch).mockImplementation(async (...args) => {
      const response = await real(...args);
      if (++n === 2) throw new TypeError("Failed to fetch");
      return response;
    });
    expect(await flushQueue()).toMatchObject({ synced: 1, remaining: 4 });
    resetQueueForTests();
    vi.mocked(fetch).mockImplementation(real);
    expect(await flushQueue()).toMatchObject({ synced: 4, remaining: 0, dropped: [] });
    expect(projects.map((p) => p.name)).toEqual(["Reading", "Bouldering"]);
    expect(subs).toEqual([{ id: 70, name: "Overhang", project: 51 }]);
  });

  it("takes the existing project with that name as the result", async () => {
    story();
    const { calls, projects } = fakeServer();
    projects.push({ id: 7, name: "Bouldering" });
    expect(await flushQueue()).toMatchObject({ synced: 5, dropped: [] });
    expect(calls.map((c) => c.url).slice(0, 3)).toEqual(["/api/v2/projects/", "/api/v2/projects/?ordering=id&limit=500&offset=0", "/api/v2/projects/7/subprojects/"]);
    expect(calls.at(-1)!.body).toMatchObject({ project_id: 7 });
  });

  it("drops what uses a rejected project and names each", async () => {
    story();
    start("other", "Reading");
    const calls = server(({ url }) =>
      url === "/api/v2/projects/" ? { status: 400, body: { error: { code: "invalid", message: "Unknown context." } } } : { status: 201, body: { id: 5 } },
    );
    const report = await flushQueue();
    expect(report.dropped.map((d) => `${describeOp(d.op)}: ${d.message}`)).toEqual([
      "project Bouldering: Unknown context.",
      "subproject Overhang of Bouldering: it used the project Bouldering, which couldn't sync.",
      "timer on Bouldering: it used the project Bouldering, which couldn't sync.",
      "logged session on Bouldering: it used the project Bouldering, which couldn't sync.",
    ]);
    /* Its stop carries a note, kept on the device for the user to recover. */
    expect(report.kept).toBe(1);
    expect(calls.map((c) => c.url)).toEqual(["/api/v2/projects/", "/api/v2/timers/"]);
    expect(report).toMatchObject({ synced: 1, remaining: 0 });
  });

  it("still stops a server timer when a subproject its time went to is rejected or discarded", async () => {
    const queue = () => {
      enqueue({ kind: "subproject", tempId: S, project_id: 3, body: { name: "Overhang", description: "" }, display: { projectName: "Gym" } });
      enqueue({ kind: "stop", target: { id: 9 }, end: "2026-11-14T19:00:00Z", subproject_allocations: [{ subproject_id: 70, allocation_bp: 4000 }, { subproject_id: S, allocation_bp: 6000 }] });
    };
    const stopped = { url: "/api/v2/timers/9/stop/", body: { end: "2026-11-14T19:00:00Z", subproject_allocations: [{ subproject_id: 70, allocation_bp: 4000 }] } };

    queue();
    const calls = server(({ url }) => (url.includes("/projects/") ? { status: 400 } : { status: 200, body: { id: 9 } }));
    expect(await flushQueue()).toMatchObject({ synced: 1, remaining: 0, dropped: [{ op: { kind: "subproject" } }] });
    expect(calls[1]).toEqual(stopped);

    queue();
    discard(String(S));
    calls.length = 0;
    expect(await flushQueue()).toMatchObject({ synced: 1, remaining: 0, dropped: [] });
    expect(calls).toEqual([stopped]);
  });

  it("discarding a project takes what uses it", () => {
    story();
    start("other", "Reading");
    expect(dependentsOf(String(P)).map((op) => op.kind)).toEqual(["subproject", "start", "stop", "session"]);
    discard(String(P));
    expect(queuedOps().map((op) => op.kind === "start" && op.uuid)).toEqual(["other"]);
  });

  it("still replays a start and stop saved by the previous version", async () => {
    const entry = "autumn:offline-queue:0:entry:op:";
    window.localStorage.setItem(`${entry}a`, JSON.stringify({ kind: "start", key: "a", uuid: "old", queuedAt: "2026-10-14T07:00:00.000Z", body: { project_id: 3, start: "2026-10-14T07:00:00Z", uuid: "old" }, display: { projectName: "Gym", subprojects: [] } }));
    window.localStorage.setItem(`${entry}b`, JSON.stringify({ kind: "stop", key: "b", queuedAt: "2026-10-14T08:00:00.000Z", target: { uuid: "old" }, end: "2026-10-14T08:00:00Z" }));
    const calls = server(() => ({ status: 201, body: { id: 42 } }));
    expect(await flushQueue()).toMatchObject({ synced: 2, remaining: 0 });
    expect(calls.map((c) => c.url)).toEqual(["/api/v2/timers/", "/api/v2/timers/42/stop/"]);
  });
});
