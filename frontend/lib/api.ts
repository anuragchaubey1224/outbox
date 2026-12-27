/**
 * Browser-side client for the outbox API.
 *
 * The key lives in localStorage rather than in a build-time variable: this dashboard is
 * self-hosted and the key is per-install, so baking it into the bundle would put it in
 * every copy of the JavaScript.
 */

const BASE = process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000";
const KEY_STORAGE = "outbox.apiKey";

export function getApiKey(): string {
  if (typeof window === "undefined") return "";
  return window.localStorage.getItem(KEY_STORAGE) ?? "";
}

export function setApiKey(key: string): void {
  window.localStorage.setItem(KEY_STORAGE, key.trim());
}

export function clearApiKey(): void {
  window.localStorage.removeItem(KEY_STORAGE);
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }

  /** True when the server is reachable but the key is wrong or missing. */
  get isAuth(): boolean {
    return this.status === 401 || this.status === 503;
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("X-API-Key", getApiKey());
  if (init.body && !(init.body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
  }

  let response: Response;
  try {
    response = await fetch(`${BASE}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(
      0,
      `Could not reach the server at ${BASE}. Is the backend running?`,
    );
  }

  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try {
      const body = await response.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      /* non-JSON error body; the status line is all we have */
    }
    throw new ApiError(response.status, detail);
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

// --- types mirroring app/api/schemas.py ------------------------------------

export type Application = {
  id: number;
  status: string;
  company: string | null;
  role_title: string | null;
  recipient_email: string;
  subject: string;
  resume_id: string;
  attachment_name: string;
  confidence: number;
  cost_usd: number;
  created_at: string;
  sent_at: string | null;
  error: string | null;
};

export type Reply = {
  id: number;
  kind: string;
  summary: string;
  urgency: string;
  action_required: boolean;
  handled: boolean;
  from_email: string;
  from_name: string | null;
  subject: string;
  body: string;
  suggested_reply: string;
  matched_by: string;
  received_at: string | null;
};

export type ApplicationDetail = Application & {
  body: string;
  extraction_json: string;
  replies: Reply[];
};

export type Resume = {
  id: string;
  label: string;
  filename: string;
  targets: string[];
  emphasises: string[];
  exists: boolean;
  size_kb: number | null;
};

export type Me = {
  id: number;
  email: string;
  full_name: string;
  telegram_chat_id: string | null;
  mail_address: string | null;
  mail_connected: boolean;
  daily_cap: number;
  auto_send: boolean;
  last_reply_check: string | null;
};

export type Stats = {
  total: number;
  by_status: Record<string, number>;
  sent_last_24h: number;
  daily_cap: number;
  total_cost_usd: number;
  replies_waiting: number;
};

// --- calls -----------------------------------------------------------------

export const api = {
  me: () => request<Me>("/api/me"),
  stats: () => request<Stats>("/api/stats"),

  applications: (limit = 50) =>
    request<Application[]>(`/api/applications?limit=${limit}`),
  application: (id: number) => request<ApplicationDetail>(`/api/applications/${id}`),
  send: (id: number) =>
    request<Application>(`/api/applications/${id}/send`, { method: "POST" }),
  discard: (id: number) =>
    request<Application>(`/api/applications/${id}/discard`, { method: "POST" }),
  redraft: (id: number, instruction?: string) =>
    request<ApplicationDetail>(`/api/applications/${id}/redraft`, {
      method: "POST",
      body: JSON.stringify({ instruction: instruction ?? null }),
    }),

  draftFromText: (text: string, note?: string, instruction?: string) => {
    const form = new FormData();
    form.set("text", text);
    if (note) form.set("note", note);
    if (instruction) form.set("instruction", instruction);
    return request<ApplicationDetail>("/api/drafts", { method: "POST", body: form });
  },
  draftFromScreenshot: (file: File, note?: string, instruction?: string) => {
    const form = new FormData();
    form.set("screenshot", file);
    if (note) form.set("note", note);
    if (instruction) form.set("instruction", instruction);
    return request<ApplicationDetail>("/api/drafts", { method: "POST", body: form });
  },

  replies: (pending = false) =>
    request<Reply[]>(`/api/replies?pending=${pending}`),
  markHandled: (id: number) =>
    request<Reply>(`/api/replies/${id}/handled`, { method: "POST" }),
  pollReplies: () =>
    request<{ checked: number; matched: number; new: number; errors: string[] }>(
      "/api/poll-replies",
      { method: "POST" },
    ),

  resumes: () => request<Resume[]>("/api/resumes"),
  uploadResume: (form: FormData) =>
    request<Resume[]>("/api/resumes", { method: "POST", body: form }),

  profile: () => request<Record<string, unknown>>("/api/me/profile"),
  putProfile: (profile: unknown) =>
    request<Record<string, unknown>>("/api/me/profile", {
      method: "PUT",
      body: JSON.stringify(profile),
    }),

  updateSettings: (payload: { daily_cap?: number; auto_send?: boolean }) =>
    request<Me>("/api/me/settings", { method: "PATCH", body: JSON.stringify(payload) }),
  connectMail: (address: string, app_password: string) =>
    request<Me>("/api/me/mail", {
      method: "POST",
      body: JSON.stringify({ address, app_password }),
    }),
  disconnectMail: () => request<Me>("/api/me/mail", { method: "DELETE" }),
};
