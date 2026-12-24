import type { components } from "@/lib/api/generated";
import { ApiClientError, type ApiErrorBody } from "@/lib/api/client";

export type AgentEvent = components["schemas"]["AgentEvent"];
export interface SSEMessage {
  id?: string;
  event: string;
  data: string;
}

export class SSEParser {
  private buffer = "";
  private dataLines: string[] = [];
  private eventName = "";
  private lastEventId: string | undefined;

  push(chunk: string, final = false): SSEMessage[] {
    this.buffer += chunk;
    const messages: SSEMessage[] = [];
    let consumed = 0;
    for (let index = 0; index < this.buffer.length; index += 1) {
      const character = this.buffer[index];
      if (character !== "\n" && character !== "\r") continue;
      if (character === "\r" && index === this.buffer.length - 1 && !final) break;
      const line = this.buffer.slice(consumed, index);
      if (character === "\r" && this.buffer[index + 1] === "\n") index += 1;
      consumed = index + 1;
      if (line === "") {
        const message = this.dispatch();
        if (message) messages.push(message);
      } else if (!line.startsWith(":")) {
        this.consumeLine(line);
      }
    }
    this.buffer = this.buffer.slice(consumed);
    if (final) {
      if (this.buffer) this.consumeLine(this.buffer);
      this.buffer = "";
      const message = this.dispatch();
      if (message) messages.push(message);
    }
    return messages;
  }

  private consumeLine(line: string): void {
    const separator = line.indexOf(":");
    const field = separator < 0 ? line : line.slice(0, separator);
    const value = separator < 0 ? "" : line.slice(separator + 1).replace(/^ /, "");
    if (field === "data") this.dataLines.push(value);
    if (field === "event") this.eventName = value;
    if (field === "id" && !value.includes("\0")) this.lastEventId = value;
  }

  private dispatch(): SSEMessage | undefined {
    if (this.dataLines.length === 0) {
      this.eventName = "";
      return undefined;
    }
    const message: SSEMessage = {
      data: this.dataLines.join("\n"),
      event: this.eventName || "message",
      ...(this.lastEventId === undefined ? {} : { id: this.lastEventId }),
    };
    this.dataLines = [];
    this.eventName = "";
    return message;
  }
}

function isAgentEvent(value: unknown): value is AgentEvent {
  if (typeof value !== "object" || value === null) return false;
  const event = value as Record<string, unknown>;
  const agents = ["manager", "flight", "stay", "activity", "budget", "system"];
  const eventTypes = [
    "run_started",
    "feasibility_result",
    "agent_started",
    "agent_progress",
    "agent_completed",
    "budget_checked",
    "revision_issued",
    "worker_retry_issued",
    "plan_ready",
    "warning",
    "error",
    "done",
  ];
  return (
    typeof event.trip_id === "string" &&
    typeof event.seq === "number" &&
    Number.isSafeInteger(event.seq) &&
    typeof event.run_seq === "number" &&
    typeof event.agent === "string" &&
    agents.includes(event.agent) &&
    typeof event.event_type === "string" &&
    eventTypes.includes(event.event_type) &&
    typeof event.message === "string"
  );
}

function isApiErrorBody(value: unknown): value is ApiErrorBody {
  if (typeof value !== "object" || value === null) return false;
  const outer = value as Record<string, unknown>;
  if (typeof outer.error !== "object" || outer.error === null) return false;
  const inner = outer.error as Record<string, unknown>;
  return typeof inner.code === "string" && typeof inner.message === "string";
}

function retryWait(milliseconds: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    if (signal.aborted) return resolve();
    const finish = () => {
      globalThis.clearTimeout(timer);
      signal.removeEventListener("abort", finish);
      resolve();
    };
    const timer = globalThis.setTimeout(finish, milliseconds);
    signal.addEventListener("abort", finish, { once: true });
  });
}

export async function streamTrip(
  tripId: string,
  onEvent: (event: AgentEvent) => void,
  options: {
    signal: AbortSignal;
    getAccessToken?: () => string | null;
    fetcher?: typeof fetch;
    apiBaseUrl?: string;
    maxRetries?: number;
    retryDelay?: (retryAttempt: number) => number;
    onConnectionState?: (
      state: "connecting" | "streaming" | "reconnecting",
      lastEventId?: string,
    ) => void;
  },
): Promise<void> {
  const baseUrl = (
    options.apiBaseUrl ??
    process.env.NEXT_PUBLIC_API_BASE_URL ??
    "http://127.0.0.1:8000"
  ).replace(/\/$/, "");
  const fetcher = options.fetcher ?? fetch;
  const maxRetries = Math.max(0, options.maxRetries ?? 5);
  let lastEventId: string | undefined;
  let reconnectAttempt = 0;
  let lastError: Error | undefined;

  while (!options.signal.aborted) {
    try {
      options.onConnectionState?.(
        reconnectAttempt === 0 ? "connecting" : "reconnecting",
        lastEventId,
      );
      const headers = new Headers({ Accept: "text/event-stream" });
      if (lastEventId) headers.set("Last-Event-ID", lastEventId);
      const token = options.getAccessToken?.();
      if (token) headers.set("Authorization", `Bearer ${token}`);
      const response = await fetcher(`${baseUrl}/api/trips/${encodeURIComponent(tripId)}/stream`, {
        headers,
        signal: options.signal,
      });
      if (!response.ok) {
        const body: unknown = await response.json().catch(() => null);
        const apiBody: ApiErrorBody = isApiErrorBody(body)
          ? body
          : { error: { code: "http_error", message: "The event stream could not be opened." } };
        throw new ApiClientError(response.status, apiBody, response.headers.get("Retry-After"));
      }
      if (!response.body) throw new Error("This browser does not support streamed responses.");
      options.onConnectionState?.("streaming", lastEventId);

      const connectedAt = Date.now();
      const parser = new SSEParser();
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let terminal = false;
      while (!terminal && !options.signal.aborted) {
        const { done, value } = await reader.read();
        const chunk = done ? decoder.decode() : decoder.decode(value, { stream: true });
        for (const message of parser.push(chunk, done)) {
          if (Date.now() - connectedAt >= 30_000) reconnectAttempt = 0;
          lastError = undefined;
          if (message.id && Number.isSafeInteger(Number(message.id))) {
            const current = Number(lastEventId ?? "0");
            lastEventId = String(Math.max(current, Number(message.id)));
          }
          let decoded: unknown;
          try {
            decoded = JSON.parse(message.data) as unknown;
          } catch {
            continue;
          }
          if (!isAgentEvent(decoded)) continue;
          options.onConnectionState?.("streaming", lastEventId);
          onEvent(decoded);
          if (
            decoded.event_type === "done" ||
            (decoded.event_type === "error" && decoded.agent === "system")
          )
            terminal = true;
        }
        if (done) break;
      }
      if (terminal || options.signal.aborted) return;
      lastError = new Error("The event stream closed before a terminal event.");
    } catch (error) {
      if (options.signal.aborted) return;
      if (error instanceof ApiClientError && error.status < 500) throw error;
      lastError = error instanceof Error ? error : new Error("The event stream disconnected.");
    }
    if (options.signal.aborted) return;
    if (reconnectAttempt >= maxRetries) {
      throw lastError ?? new Error("The event stream reconnect limit was reached.");
    }
    reconnectAttempt += 1;
    options.onConnectionState?.("reconnecting", lastEventId);
    const backoff = Math.min(30_000, 500 * 2 ** Math.min(reconnectAttempt, 6));
    const waitMs =
      options.retryDelay?.(reconnectAttempt) ?? Math.round(backoff * (0.75 + Math.random() * 0.5));
    await retryWait(Math.max(0, waitMs), options.signal);
  }
}
