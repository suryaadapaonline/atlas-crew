import type { components } from "@/lib/api/generated";

export type AgentEvent = components["schemas"]["AgentEvent"];
export type TripStatus = components["schemas"]["TripStatusResponse"]["status"];
export type AgentStatus = "idle" | "working" | "complete" | "error";

export interface AgentViewState {
  status: AgentStatus;
  latestMessage: string;
  lastSeq: number;
}

export interface BudgetHistoryEntry {
  seq: number;
  revision: number;
  totalMinor: number;
  currency?: "INR" | "USD" | "EUR" | "GBP" | "JPY";
  remainingMinor?: number;
  overrunMinor?: number;
  allocation?: Record<string, number>;
  actual?: Record<string, number>;
  budgetMinor?: number;
  withinBudget?: boolean;
}

export interface TripViewState {
  events: AgentEvent[];
  seenSeqs: number[];
  agents: Partial<Record<AgentEvent["agent"], AgentViewState>>;
  currentRevision: number;
  budgetHistory: BudgetHistoryEntry[];
  warnings: string[];
  finalStatus: TripStatus | null;
  terminalEvent: AgentEvent | null;
}

export const initialTripViewState: TripViewState = {
  events: [],
  seenSeqs: [],
  agents: {},
  currentRevision: 0,
  budgetHistory: [],
  warnings: [],
  finalStatus: null,
  terminalEvent: null,
};

const validTripStatuses = new Set<TripStatus>([
  "queued",
  "running",
  "completed",
  "infeasible",
  "over_budget",
  "degraded",
  "failed",
]);

function objectPayload(event: AgentEvent): Record<string, unknown> {
  return event.payload ?? {};
}

function statusFromTerminal(event: AgentEvent): TripStatus {
  if (event.event_type === "error") return "failed";
  const status = objectPayload(event).status;
  return typeof status === "string" && validTripStatuses.has(status as TripStatus)
    ? (status as TripStatus)
    : "completed";
}

function derive(events: AgentEvent[], seenSeqs: number[]): TripViewState {
  const agents: TripViewState["agents"] = {};
  let currentRevision = 0;
  const budgetHistory: BudgetHistoryEntry[] = [];
  const warnings: string[] = [];
  let terminalEvent: AgentEvent | null = null;

  for (const event of events) {
    if (event.agent !== "system") {
      const prior = agents[event.agent];
      const status: AgentStatus =
        event.event_type === "error"
          ? "error"
          : event.event_type === "agent_completed"
            ? "complete"
            : ["agent_started", "worker_retry_issued"].includes(event.event_type)
              ? "working"
              : (prior?.status ?? "idle");
      agents[event.agent] = { status, latestMessage: event.message, lastSeq: event.seq };
    }

    if (event.event_type === "revision_issued") {
      const announcedRevision = objectPayload(event).revision_no;
      currentRevision = Math.max(
        currentRevision,
        typeof announcedRevision === "number" ? announcedRevision : event.revision_no,
      );
    }
    if (event.event_type === "budget_checked") {
      const payload = objectPayload(event);
      if (typeof payload.total_minor === "number") {
        budgetHistory.push({
          seq: event.seq,
          revision: event.revision_no,
          totalMinor: payload.total_minor,
          ...(typeof payload.remaining_minor === "number"
            ? { remainingMinor: payload.remaining_minor }
            : {}),
          ...(typeof payload.overrun_minor === "number"
            ? { overrunMinor: payload.overrun_minor }
            : {}),
          ...(typeof payload.currency === "string" &&
          ["INR", "USD", "EUR", "GBP", "JPY"].includes(payload.currency)
            ? { currency: payload.currency as BudgetHistoryEntry["currency"] }
            : {}),
          ...(typeof payload.allocation === "object" && payload.allocation !== null
            ? {
                allocation: Object.fromEntries(
                  Object.entries(payload.allocation).filter(
                    (entry): entry is [string, number] => typeof entry[1] === "number",
                  ),
                ),
              }
            : {}),
          actual: Object.fromEntries(
            ["flights_minor", "stay_minor", "activities_minor", "daily_living_minor"].flatMap(
              (key) => (typeof payload[key] === "number" ? [[key, payload[key] as number]] : []),
            ),
          ),
          ...(typeof payload.budget_minor === "number"
            ? { budgetMinor: payload.budget_minor }
            : {}),
          ...(typeof payload.within_budget === "boolean"
            ? { withinBudget: payload.within_budget }
            : {}),
        });
      }
    }
    if (event.event_type === "warning") warnings.push(event.message);
    if (event.event_type === "done" || (event.event_type === "error" && event.agent === "system")) {
      terminalEvent = event;
    }
  }

  return {
    events,
    seenSeqs,
    agents,
    currentRevision,
    budgetHistory,
    warnings: [...new Set(warnings)],
    finalStatus: terminalEvent ? statusFromTerminal(terminalEvent) : null,
    terminalEvent,
  };
}

/** Dedupe by the server sequence and re-derive in order, making replay safe. */
export function reduceEvents(state: TripViewState, incoming: AgentEvent): TripViewState {
  if (state.seenSeqs.includes(incoming.seq)) return state;
  const seenSeqs = [...state.seenSeqs, incoming.seq].sort((first, second) => first - second);
  if (incoming.payload?.debug === true) return { ...state, seenSeqs };
  const events = [...state.events, incoming].sort((first, second) => first.seq - second.seq);
  return derive(events, seenSeqs);
}
