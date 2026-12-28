import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { FinishedPlan, TerminalStatus } from "@/components/trip-page";
import { DemoDataBadge } from "@/components/demo-data-badge";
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

  it("shows one demo notice and local zones on flight legs and the day heading", () => {
    const markup = renderToStaticMarkup(
      createElement(FinishedPlan, {
        plan: {
          trip_id: "test-trip",
          status: "completed",
          currency: "INR",
          summary: "A city break.",
          revision_count: 0,
          selected_flight: {
            id: "flight-1",
            airline: "Atlas",
            flight_number: "AT123",
            origin: "Bengaluru",
            destination: "Paris",
            depart_at: "2027-01-10T08:30:00",
            arrival_at: "2027-01-10T12:00:00",
            return_at: "2027-01-14T18:15:00",
            return_arrival_at: "2027-01-15T04:00:00",
            departure_timezone: "Asia/Kolkata",
            destination_timezone: "Europe/Paris",
            stops: 0,
            duration_minutes: 180,
            cabin_class: "economy",
            price_minor: 100000,
            currency: "INR",
            tier: "mid",
            is_refundable: false,
            source: "mock",
          },
          day_plans: [
            {
              day_index: 1,
              date: "2027-01-10",
              timezone: "Europe/Paris",
              theme: "A stroll",
              day_cost_minor: 0,
              items: [
                {
                  candidate_id: "place-1",
                  name: "Garden walk",
                  category: "nature",
                  neighborhood: "Centre",
                  lat: 48.86,
                  lon: 2.34,
                  slot: "afternoon",
                  start_time: "14:00",
                  end_time: "15:00",
                  duration_minutes: 60,
                  cost_minor: 0,
                  notes: "Free",
                  source: "mock",
                },
              ],
            },
          ],
        },
      }),
    );
    expect(markup).toContain("Prices and places are demo data.");
    expect(markup.match(/Prices and places are demo data/g)).toHaveLength(1);
    expect(markup).toContain("Local zones: Asia/Kolkata");
    expect(markup).toContain("Local time: Europe/Paris");
    expect(markup).toContain("Arrive 2027-01-15 04:00");
    expect(markup).not.toContain("14:00 (Europe/Paris)");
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

  it("shows persistence warning diagnostics only in development", () => {
    const plan = {
      trip_id: "test-trip",
      status: "completed" as const,
      currency: "INR" as const,
      summary: "Saved locally.",
      revision_count: 0,
      warnings: ["The plan finished, but part of the trip could not be saved."],
      development_details: [
        {
          stage: "persist_itinerary_items",
          status_code: 400,
          postgres_code: "PGRST102",
          message: "Rows must have the same columns",
          details: "test detail",
          hint: "test hint",
        },
      ],
    };
    vi.stubEnv("NODE_ENV", "development");
    const development = renderToStaticMarkup(createElement(FinishedPlan, { plan }));
    expect(development).toContain("Technical details (development only)");
    expect(development).toContain("persist_itinerary_items");
    expect(development).toContain("test hint");
    vi.stubEnv("NODE_ENV", "production");
    const production = renderToStaticMarkup(createElement(FinishedPlan, { plan }));
    expect(production).not.toContain("Technical details (development only)");
    expect(production).not.toContain("PGRST102");
    vi.unstubAllEnvs();
  });

  it("keeps a separator in quiet demo badges", () => {
    const markup = renderToStaticMarkup(
      createElement(DemoDataBadge, { source: "mock", quiet: true }),
    );
    expect(markup).toContain("Demo <span");
    expect(markup).toContain(">data</span>");
  });
});
