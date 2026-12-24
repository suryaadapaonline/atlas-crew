import type { components } from "@/lib/api/generated";

export type ApiErrorBody = components["schemas"]["ApiErrorResponse"];
export type CreateTripRequest = components["schemas"]["TripRequest"];
export type CreateTripResult = components["schemas"]["CreateTripResponse"];
export type TripResult = components["schemas"]["TripStatusResponse"];

const apiBaseUrl = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000").replace(
  /\/$/,
  "",
);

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

export async function createTrip(
  request: CreateTripRequest,
  options: { idempotencyKey?: string; signal?: AbortSignal; accessToken?: string } = {},
): Promise<CreateTripResult> {
  const headers = new Headers({ "Content-Type": "application/json" });
  if (options.idempotencyKey) headers.set("Idempotency-Key", options.idempotencyKey);
  if (options.accessToken) headers.set("Authorization", `Bearer ${options.accessToken}`);
  const response = await fetch(`${apiBaseUrl}/api/trips`, {
    method: "POST",
    headers,
    body: JSON.stringify(request),
    signal: options.signal,
  });
  return readResponse<CreateTripResult>(response);
}

export async function getTrip(
  tripId: string,
  options: { signal?: AbortSignal; accessToken?: string } = {},
): Promise<TripResult> {
  const headers = new Headers();
  if (options.accessToken) headers.set("Authorization", `Bearer ${options.accessToken}`);
  const response = await fetch(`${apiBaseUrl}/api/trips/${encodeURIComponent(tripId)}`, {
    headers,
    signal: options.signal,
  });
  return readResponse<TripResult>(response);
}
