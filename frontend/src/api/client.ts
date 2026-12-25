import createClient, { type Middleware } from "openapi-fetch";
import type { paths } from "./schema";
import { csrfToken } from "@/lib/csrf";
import { ApiError, toApiError } from "./errors";

const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);

const sessionAuth: Middleware = {
  onRequest({ request }) {
    request.headers.set("X-Requested-With", "XMLHttpRequest");
    if (UNSAFE.has(request.method)) request.headers.set("X-CSRFToken", csrfToken());
    return request;
  },
  onResponse({ response }) {
    /* A session that expired mid-use: send the user through login and back. */
    if (response.status === 401 || (response.redirected && response.url.includes("/login"))) {
      redirectToLogin();
    }
    return response;
  },
};

export function redirectToLogin() {
  const next = window.location.pathname + window.location.search;
  window.location.assign(`/login/?next=${encodeURIComponent(next)}`);
}

export const api = createClient<paths>({ baseUrl: "", credentials: "same-origin" });
api.use(sessionAuth);

/* openapi-fetch resolves to {data, error, response}; every caller here wants
   the data or a thrown ApiError, so TanStack Query sees failures as failures. */
export async function unwrap<T>(
  promise: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  let result: { data?: T; error?: unknown; response: Response };
  try {
    result = await promise;
  } catch (cause) {
    throw new ApiError(0, "network", "Can't reach Autumn. Check your connection.", cause);
  }
  const { data, error, response } = result;
  if (!response.ok) throw toApiError(response.status, error);
  return data as T;
}

/* A plain fetch with the session. No answer, or one that isn't OK, is thrown as
   an ApiError; an expired session also goes to the login page. */
export async function fetchOk(
  url: string,
  { headers, ...init }: RequestInit & { headers?: Record<string, string> } = {},
): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(url, {
      ...init,
      credentials: "same-origin",
      headers: { "X-Requested-With": "XMLHttpRequest", ...headers },
    });
  } catch (cause) {
    throw new ApiError(0, "network", "Can't reach Autumn. Check your connection.", cause);
  }
  if (response.status === 401) redirectToLogin();
  if (!response.ok) throw toApiError(response.status, await response.json().catch(() => undefined));
  return response;
}

/* Outside the typed client, which has no FormData bodies (file uploads). */
export async function requestJson<T>(
  method: string,
  url: string,
  body?: unknown,
  { signal }: { signal?: AbortSignal } = {},
): Promise<T> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined && !(body instanceof FormData)) headers["Content-Type"] = "application/json";
  if (UNSAFE.has(method)) headers["X-CSRFToken"] = csrfToken();
  const response = await fetchOk(url, {
    method,
    headers,
    signal,
    body: body === undefined ? undefined : body instanceof FormData ? body : JSON.stringify(body),
  });
  const text = await response.text();
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch {
    /* empty, or not JSON */
  }
  return parsed as T;
}
