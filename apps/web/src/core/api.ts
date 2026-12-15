// Thin fetch wrapper. Errors carry the server's structured detail so the UI can explain them.

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    public detail: Record<string, unknown> = {},
  ) {
    super(typeof detail.message === "string" ? detail.message : code);
  }
}

/** Thrown when the server could not be reached at all (LAN down, server off). */
export class OfflineError extends Error {
  constructor() {
    super("The RV server is unreachable. Nothing was saved.");
  }
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, headers, ...rest } = init;
  let res: Response;
  try {
    res = await fetch(path, {
      credentials: "same-origin",
      ...rest,
      headers: { ...(json !== undefined ? { "Content-Type": "application/json" } : {}), ...headers },
      body: json !== undefined ? JSON.stringify(json) : rest.body,
    });
  } catch {
    throw new OfflineError();
  }
  if (res.status === 204) return undefined as T;
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    // FastAPI validation errors are a list; show their messages ("Value error, Choose the entity…").
    const detail = Array.isArray(body.detail)
      ? { code: "invalid", message: body.detail.map((d: { msg?: string }) => String(d.msg ?? "").replace(/^Value error, /, "")).join(" ") }
      : typeof body.detail === "object" && body.detail !== null ? body.detail : { message: String(body.detail ?? res.statusText) };
    throw new ApiError(res.status, String(detail.code ?? res.status), detail);
  }
  return body as T;
}

export const post = <T>(path: string, json?: unknown) => api<T>(path, { method: "POST", json });
export const put = <T>(path: string, json?: unknown) => api<T>(path, { method: "PUT", json });
export const patch = <T>(path: string, json?: unknown) => api<T>(path, { method: "PATCH", json });

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    const messages: Record<string, string> = {
      invalid_credentials: "Wrong username or password.",
      username_taken: "That username is already used.",
      last_admin: "At least one active admin is required.",
      version_conflict: "Someone else changed this first. The latest version has been loaded.",
      module_disabled: "This module is turned off.",
      forbidden: "Your role does not allow this.",
    };
    return messages[err.code] ?? err.message;
  }
  if (err instanceof Error) return err.message;
  return "Something went wrong.";
}
