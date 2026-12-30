import type { components } from "@/lib/api/generated";
import { loginPathForCurrentPage } from "@/lib/auth/redirect";
import { createClient } from "@/lib/supabase/client";

export type ApiErrorBody = components["schemas"]["ApiErrorResponse"];
export type CreateTripRequest = components["schemas"]["TripRequest"];
export type CreateTripResult = components["schemas"]["CreateTripResponse"];
export type TripResult = components["schemas"]["TripStatusResponse"];
export type TripListResult = components["schemas"]["TripListResponse"];

export class ApiConfigurationError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ApiConfigurationError";
  }
}

export function getApiBaseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_BASE_URL;
  if (configured === undefined) return "http://127.0.0.1:8000";
  const value = configured.trim();
  if (!value) {
    throw new ApiConfigurationError(
      "Planning API configuration problem: NEXT_PUBLIC_API_BASE_URL is empty. Set it in frontend/.env.local and restart Next.js.",
    );
  }
  try {
    const url = new URL(value);
    if (url.protocol !== "http:" && url.protocol !== "https:") throw new Error("bad protocol");
  } catch {
    throw new ApiConfigurationError(
      "Planning API configuration problem: NEXT_PUBLIC_API_BASE_URL must be a valid HTTP or HTTPS URL.",
    );
  }
  return value.replace(/\/$/, "");
}

export function describeApiFailure(error: unknown): string {
  if (error instanceof ApiConfigurationError) return error.message;
  if (
    error instanceof TypeError ||
    (error instanceof Error && /failed to fetch|networkerror/i.test(error.message))
  ) {
    let origin = "the configured API";
    try {
      origin = new URL(getApiBaseUrl()).origin;
    } catch (configError) {
      if (configError instanceof Error) return configError.message;
    }
    return `Could not reach the planning API at ${origin}. Check that FastAPI is running and API_CORS_ORIGINS includes http://localhost:3000.`;
  }
  return error instanceof Error ? error.message : "The planner could not start. Try again.";
}

export interface SessionAuthClient {
  auth: {
    getSession(): Promise<{ data: { session: { access_token: string } | null } }>;
    refreshSession(): Promise<{
      data: { session: { access_token: string } | null };
      error?: unknown;
    }>;
    signOut(): Promise<unknown>;
  };
}

export class ApiClientError extends Error {
  readonly status: number;
  readonly body: ApiErrorBody;
  readonly retryAfter: string | null;

  constructor(status: number, body: ApiErrorBody, retryAfter: string | null = null) {
    super(body.error.message);
    this.name = "ApiClientError";
    this.status = status;
    this.body = body;
    this.retryAfter = retryAfter;
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isApiErrorBody(value: unknown): value is ApiErrorBody {
  if (!isRecord(value) || !isRecord(value.error)) return false;
  return typeof value.error.code === "string" && typeof value.error.message === "string";
}

async function readResponse<T>(response: Response): Promise<T> {
  if (response.ok) return (await response.json()) as T;
  const body: unknown = await response.json().catch(() => null);
  const errorBody: ApiErrorBody = isApiErrorBody(body)
    ? body
    : { error: { code: "http_error", message: "The planning service returned an error." } };
  throw new ApiClientError(response.status, errorBody, response.headers.get("Retry-After"));
}

export async function fetchWithSession(
  input: RequestInfo | URL,
  init: RequestInit = {},
  options: {
    authClient?: SessionAuthClient;
    fetcher?: typeof fetch;
    onAuthFailure?: () => void | Promise<void>;
  } = {},
): Promise<Response> {
  const authClient = options.authClient ?? (createClient() as SessionAuthClient);
  const fetcher = options.fetcher ?? fetch;
  const originalHeaders = new Headers(init.headers);
  const { data } = await authClient.auth.getSession();
  if (data.session?.access_token)
    originalHeaders.set("Authorization", `Bearer ${data.session.access_token}`);
  let response = await fetcher(input, { ...init, headers: originalHeaders });
  if (response.status !== 401) return response;

  let refreshedToken: string | null = null;
  try {
    const refreshed = await authClient.auth.refreshSession();
    refreshedToken = refreshed.data.session?.access_token ?? null;
  } catch {
    refreshedToken = null;
  }
  if (refreshedToken) {
    const retryHeaders = new Headers(init.headers);
    retryHeaders.set("Authorization", `Bearer ${refreshedToken}`);
    response = await fetcher(input, { ...init, headers: retryHeaders });
  }
  if (response.status === 401) {
    let reason: unknown;
    if (process.env.NODE_ENV === "development" && !response.bodyUsed) {
      const body: unknown = await response
        .clone()
        .json()
        .catch(() => null);
      if (isApiErrorBody(body) && Array.isArray(body.error.details)) {
        reason = body.error.details[0]?.reason;
      }
    }
    try {
      await authClient.auth.signOut();
    } catch {
      // Local expiry handling still redirects if Supabase is offline.
    }
    if (options.onAuthFailure) await options.onAuthFailure();
    else if (typeof window !== "undefined") {
      window.location.assign(
        loginPathForCurrentPage(
          window.location.pathname,
          window.location.search,
          "session-expired",
          reason,
        ),
      );
    }
  }
  return response;
}

export async function createTrip(
  request: CreateTripRequest,
  options: {
    idempotencyKey?: string;
    llmMode?: "fake" | "gemini";
    signal?: AbortSignal;
    authClient?: SessionAuthClient;
    fetcher?: typeof fetch;
    onAuthFailure?: () => void | Promise<void>;
  } = {},
): Promise<CreateTripResult> {
  const headers = new Headers({ "Content-Type": "application/json" });
  if (options.idempotencyKey) headers.set("Idempotency-Key", options.idempotencyKey);
  if (options.llmMode === "gemini") headers.set("X-LLM-Mode", "gemini");
  const response = await fetchWithSession(
    `${getApiBaseUrl()}/api/trips`,
    {
      method: "POST",
      headers,
      body: JSON.stringify(request),
      signal: options.signal,
    },
    options,
  );
  return readResponse<CreateTripResult>(response);
}

export async function getTrip(
  tripId: string,
  options: {
    signal?: AbortSignal;
    authClient?: SessionAuthClient;
    fetcher?: typeof fetch;
    onAuthFailure?: () => void | Promise<void>;
  } = {},
): Promise<TripResult> {
  const response = await fetchWithSession(
    `${getApiBaseUrl()}/api/trips/${encodeURIComponent(tripId)}`,
    { signal: options.signal },
    options,
  );
  return readResponse<TripResult>(response);
}

export async function listTrips(
  options: {
    offset?: number;
    limit?: number;
    signal?: AbortSignal;
    authClient?: SessionAuthClient;
    fetcher?: typeof fetch;
    onAuthFailure?: () => void | Promise<void>;
  } = {},
): Promise<TripListResult> {
  const params = new URLSearchParams({
    offset: String(options.offset ?? 0),
    limit: String(options.limit ?? 20),
  });
  const response = await fetchWithSession(
    `${getApiBaseUrl()}/api/trips?${params.toString()}`,
    { signal: options.signal },
    options,
  );
  return readResponse<TripListResult>(response);
}

export async function deleteTrip(
  tripId: string,
  options: {
    signal?: AbortSignal;
    authClient?: SessionAuthClient;
    fetcher?: typeof fetch;
    onAuthFailure?: () => void | Promise<void>;
  } = {},
): Promise<void> {
  const response = await fetchWithSession(
    `${getApiBaseUrl()}/api/trips/${encodeURIComponent(tripId)}`,
    { method: "DELETE", signal: options.signal },
    options,
  );
  if (response.ok) return;
  await readResponse<never>(response);
}
