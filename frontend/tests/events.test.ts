import { describe, expect, it } from "vitest";
import type { AgentEvent } from "@/lib/events";
import { initialTripViewState, reduceEvents } from "@/lib/events";

function event(
  overrides: Partial<AgentEvent> & Pick<AgentEvent, "seq" | "event_type">,
): AgentEvent {
  const { seq, event_type, ...rest } = overrides;
  return {
    trip_id: "trip-1",
    seq,
    run_seq: seq,
    agent: "system",
    event_type,
    revision_no: 0,
    message: event_type,
    ...rest,
  };
}

describe("reduceEvents", () => {
  it("dedupes replayed events and tolerates out-of-order delivery", () => {
    let state = reduceEvents(
      initialTripViewState,
      event({
        seq: 3,
        event_type: "agent_completed",
        agent: "flight",
        message: "Flight selected",
      }),
    );
    state = reduceEvents(
      state,
      event({
        seq: 1,
        event_type: "agent_started",
        agent: "flight",
        message: "Searching flights",
      }),
    );
    const duplicate = reduceEvents(
      state,
      event({
        seq: 1,
        event_type: "agent_started",
        agent: "flight",
        message: "duplicate replay",
      }),
    );

    expect(duplicate).toBe(state);
    expect(state.events.map((item) => item.seq)).toEqual([1, 3]);
    expect(state.agents.flight).toEqual({
      status: "complete",
      latestMessage: "Flight selected",
      lastSeq: 3,
    });
  });

  it("tracks revisions, budget history, and unique user warnings", () => {
    let state = initialTripViewState;
    state = reduceEvents(
      state,
      event({
        seq: 1,
        event_type: "budget_checked",
        revision_no: 0,
        payload: { total_minor: 8000, budget_minor: 9000, within_budget: true },
      }),
    );
    state = reduceEvents(state, event({ seq: 2, event_type: "revision_issued", revision_no: 1 }));
    state = reduceEvents(
      state,
      event({
        seq: 3,
        event_type: "budget_checked",
        revision_no: 1,
        payload: { total_minor: 7200, budget_minor: 9000, within_budget: true },
      }),
    );
    state = reduceEvents(
      state,
      event({ seq: 4, event_type: "warning", message: "Some timing is tight." }),
    );
    state = reduceEvents(
      state,
      event({ seq: 5, event_type: "warning", message: "Some timing is tight." }),
    );

    expect(state.currentRevision).toBe(1);
    expect(state.budgetHistory.map((entry) => entry.totalMinor)).toEqual([8000, 7200]);
    expect(state.warnings).toEqual(["Some timing is tight."]);
  });

  it.each(["infeasible", "degraded", "over_budget"] as const)(
    "retains terminal status %s when it arrives before replayed events",
    (status) => {
      let state = reduceEvents(
        initialTripViewState,
        event({
          seq: 4,
          event_type: "done",
          payload: { status },
          message: "finished",
        }),
      );
      state = reduceEvents(
        state,
        event({ seq: 2, event_type: "agent_progress", agent: "activity" }),
      );

      expect(state.finalStatus).toBe(status);
      expect(state.terminalEvent?.seq).toBe(4);
    },
  );

  it("does not treat a worker error event as the run terminal", () => {
    const state = reduceEvents(
      initialTripViewState,
      event({
        seq: 1,
        event_type: "error",
        agent: "flight",
        message: "Flight worker failed",
      }),
    );
    expect(state.agents.flight?.status).toBe("error");
    expect(state.terminalEvent).toBeNull();
  });

  it("keeps internal debug progress out of user-visible state but dedupes it", () => {
    const debugEvent = event({
      seq: 1,
      event_type: "agent_progress",
      agent: "activity",
      message: "Internal sequencing detail",
      payload: { debug: true },
    });
    const state = reduceEvents(initialTripViewState, debugEvent);

    expect(state.events).toEqual([]);
    expect(state.agents.activity).toBeUndefined();
    expect(state.seenSeqs).toEqual([1]);
    expect(reduceEvents(state, debugEvent)).toBe(state);
  });

  it("maps a system error terminal to failed", () => {
    const state = reduceEvents(
      initialTripViewState,
      event({ seq: 1, event_type: "error", agent: "system", message: "Sanitized failure" }),
    );
    expect(state.finalStatus).toBe("failed");
    expect(state.terminalEvent?.event_type).toBe("error");
  });
});
