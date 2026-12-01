export type Session = {
  access: string;
  refresh: string;
};

export type Membership = {
  role: string;
  organization: {
    id: string;
    name: string;
    slug: string;
    status: string;
    plan: string;
    monthly_run_limit: number;
  };
};

export type Member = {
  user_id: string;
  email: string;
  full_name: string;
  role: string;
};

export type Workflow = {
  id: string;
  name: string;
  description: string | null;
  status: string;
  current_version: number | null;
  updated_at: string;
};

export type WorkflowRun = {
  id: string;
  workflow_id: string;
  status: string;
  outcome: string | null;
  trigger_type: string;
  created_at: string;
};

const STORAGE_KEY = "autodash.session";

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function readSession(): Session | null {
  const raw = localStorage.getItem(STORAGE_KEY);
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Session;
    if (!parsed.access || !parsed.refresh) return null;
    return parsed;
  } catch {
    return null;
  }
}

export function writeSession(session: Session) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify(session));
}

export function clearSession() {
  localStorage.removeItem(STORAGE_KEY);
}

export function userIdFromAccess(token: string): string | null {
  const part = token.split(".")[1];
  if (!part) return null;
  try {
    const json = atob(part.replace(/-/g, "+").replace(/_/g, "/"));
    const payload = JSON.parse(json) as { sub?: string };
    return payload.sub ?? null;
  } catch {
    return null;
  }
}

function apiBase() {
  return import.meta.env.VITE_API_URL ?? "";
}

async function errorMessage(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail) && body.detail[0] && typeof body.detail[0] === "object") {
      const first = body.detail[0] as { msg?: string };
      if (first.msg) return first.msg;
    }
  } catch {
    /* The body was not JSON. */
  }
  if (response.status === 401) return "Email or password is incorrect.";
  return "The request could not be completed.";
}

async function refreshSession(refresh: string): Promise<Session | null> {
  const response = await fetch(`${apiBase()}/api/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: refresh }),
  });
  if (!response.ok) {
    clearSession();
    return null;
  }
  const body = (await response.json()) as { access_token: string; refresh_token: string };
  const next = { access: body.access_token, refresh: body.refresh_token };
  writeSession(next);
  return next;
}

export async function api<T>(path: string, options: RequestInit = {}, allowRefresh = true): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const session = readSession();
  if (session && !headers.has("Authorization")) headers.set("Authorization", `Bearer ${session.access}`);

  let response: Response;
  try {
    response = await fetch(`${apiBase()}${path}`, { ...options, headers });
  } catch {
    throw new ApiError(0, "Cannot reach the API. Start it on port 8000, then try again.");
  }

  if (response.status === 401 && allowRefresh && session && path !== "/api/auth/refresh" && path !== "/api/auth/login") {
    const next = await refreshSession(session.refresh);
    if (next) return api<T>(path, options, false);
  }

  if (!response.ok) throw new ApiError(response.status, await errorMessage(response));
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export async function login(email: string, password: string): Promise<Session> {
  const body = await api<{ access_token: string; refresh_token: string }>("/api/auth/login", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
  const session = { access: body.access_token, refresh: body.refresh_token };
  writeSession(session);
  return session;
}

export async function logout() {
  const session = readSession();
  clearSession();
  if (!session) return;
  try {
    await fetch(`${apiBase()}/api/auth/logout`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: session.refresh }),
    });
  } catch {
    /* The local session is already cleared. */
  }
}
