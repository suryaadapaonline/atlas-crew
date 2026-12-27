import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { FinishedPlan, TerminalStatus } from "@/components/trip-page";
import { initialTripViewState, reduceEvents } from "@/lib/events";
import { terminalEventFixtures } from "./fixtures/terminal-events";

describe("trip terminal page states", () => {
  for (const fixture of terminalEventFixtures) {
    it(`renders the recorded ${fixture.payload?.status ?? "failed"} terminal state`, () => {
      const state = reduceEvents(initialTripViewState, fixture);
      const terminalStatus = state.finalStatus;
      expect(terminalStatus).not.toBeNull();
      if (!terminalStatus) throw new Error("Fixture did not produce a terminal status.");
      if (terminalStatus === "completed") {
        const markup = renderToStaticMarkup(
          createElement(FinishedPlan, {
            plan: {
              trip_id: fixture.trip_id,
              status: "completed",
              currency: "INR",
              summary: "A thoughtful four-night plan.",
              revision_count: 0,
            },
          }),
        );
        expect(markup).toContain("Your journey");
        expect(markup).toContain("A thoughtful four-night plan.");
        return;
      }
      const markup = renderToStaticMarkup(
        createElement(TerminalStatus, { status: terminalStatus, plan: null }),
      );
      expect(markup).toContain("<h2");
    });
  }

  it("renders a specific unavailable page for a 404 and retry timing for 429", () => {
    const unavailable = renderToStaticMarkup(
      createElement(TerminalStatus, {
        status: "queued",
        plan: null,
        error: "This trip is no longer available. The planning service may have restarted.",
      }),
    );
    const limited = renderToStaticMarkup(
      createElement(TerminalStatus, {
        status: "queued",
        plan: null,
        error: "The service is busy right now.",
        retryAfter: "12",
      }),
    );
    expect(unavailable).toContain("This trip is no longer available");
    expect(limited).toContain("Try again after 12 seconds");
  });

  it("renders a network offline message", () => {
    const markup = renderToStaticMarkup(
      createElement(TerminalStatus, { status: "running", plan: null, offline: true }),
    );
    expect(markup).toContain("You are offline");
  });

  it("shows sanitized technical details only in development", () => {
    vi.stubEnv("NODE_ENV", "development");
    const developmentMarkup = renderToStaticMarkup(
      createElement(TerminalStatus, {
        status: "failed",
        plan: null,
        developmentDetails: {
          stage: "persist_agent_logs",
          exception_class: "SupabasePersistenceError",
          error_code: "42501",
        },
      }),
    );
    expect(developmentMarkup).toContain("Technical details (development only)");
    expect(developmentMarkup).toContain("persist_agent_logs");
    vi.unstubAllEnvs();

    const productionMarkup = renderToStaticMarkup(
      createElement(TerminalStatus, {
        status: "failed",
        plan: null,
        developmentDetails: { stage: "persist_agent_logs" },
      }),
    );
    expect(productionMarkup).not.toContain("Technical details (development only)");
    expect(productionMarkup).not.toContain("persist_agent_logs");
  });
});
