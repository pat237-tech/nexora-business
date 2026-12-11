// Client de l'API Nexora.
// Le jeton d'accès (15 min) reste en mémoire uniquement ; le jeton de renouvellement
// est un cookie HttpOnly que le JavaScript ne peut pas lire.

let accessToken: string | null = null;

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public data: Record<string, unknown> = {},
  ) {
    super(message);
  }
}

export function setAccessToken(token: string | null) {
  accessToken = token;
}

export function hasSession() {
  return accessToken !== null;
}

async function raw(method: string, path: string, body?: unknown): Promise<Response> {
  const headers: Record<string, string> = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  return fetch(`/api${path}`, {
    method,
    headers,
    credentials: "same-origin",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export async function refreshSession(): Promise<boolean> {
  const r = await raw("POST", "/auth/token/refresh");
  if (!r.ok) {
    accessToken = null;
    return false;
  }
  const data = await r.json();
  accessToken = data.access;
  return true;
}

export async function api<T = Record<string, unknown>>(method: string, path: string, body?: unknown): Promise<T> {
  let r = await raw(method, path, body);
  if (r.status === 401 && accessToken && !path.startsWith("/auth/")) {
    if (await refreshSession()) r = await raw(method, path, body);
  }
  if (r.status === 204) return {} as T;
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    throw new ApiError(r.status, (data.error as string) ?? "error", (data.detail as string) ?? r.statusText, data);
  }
  return data as T;
}

export function firstError(err: unknown, fallback: string): string {
  if (err instanceof ApiError) {
    const pwd = err.data.password;
    if (Array.isArray(pwd) && pwd.length) return pwd.join(" ");
    return err.message || fallback;
  }
  return fallback;
}
