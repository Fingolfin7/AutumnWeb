import { classifyMessage, isFinal, projectPercent, succeeded } from "./importStream";

describe("importStream", () => {
  it("classifies lines", () => {
    expect(classifyMessage("Error: Invalid JSON file")).toBe("error");
    expect(classifyMessage("Import completed successfully!")).toBe("success");
    expect(classifyMessage("Warning: overlapping session")).toBe("warning");
    expect(classifyMessage("Processing 2 sessions for Error tracker")).toBe("info");
  });

  it("reads project progress", () => {
    expect(projectPercent("Processing project 3/12: Foo")).toBe(25);
    expect(projectPercent("Processing 3 sessions")).toBeNull();
  });

  it("knows when the stream is over", () => {
    expect(isFinal("Import completed successfully!")).toBe(true);
    expect(isFinal("Import completed with skipped projects: A")).toBe(true);
    expect(isFinal("Error: boom")).toBe(true);
    expect(isFinal("Processing project 1/2: Error tracker")).toBe(false);
    expect(isFinal("Skipping existing project: Completed work")).toBe(false);
    expect(succeeded("Import completed with skipped projects: A")).toBe(true);
    expect(succeeded("Import completed successfully!")).toBe(true);
  });
});
