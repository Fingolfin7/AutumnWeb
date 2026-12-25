/* The import progress stream (core/api_v2/import_export.py, ImportUploadStreamView):
   Server-sent events whose data is {"message": "..."}, one line per step of
   core.importer.iter_import. */

export type LogKind = "error" | "success" | "warning" | "info";

export function classifyMessage(message: string): LogKind {
  const lower = message.toLowerCase();
  if (lower.includes("error")) return "error";
  if (lower.includes("success")) return "success";
  if (lower.includes("warning")) return "warning";
  return "info";
}

/* "Processing project 3/12: Name" -> 25 percent: the bar counts the project
   being worked on. */
export function projectPercent(message: string): number | null {
  const match = /Processing project (\d+)\/(\d+)/.exec(message);
  return match && (Number(match[1]) / Number(match[2])) * 100;
}

/* The stream ends after a completion line or an error line. */
export function isFinal(message: string): boolean {
  return message.includes("completed") || message.toLowerCase().includes("error");
}

export function succeeded(message: string): boolean {
  return message.includes("completed successfully");
}
