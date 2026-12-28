"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { BedDouble, CircleAlert, Plane } from "lucide-react";
import type { components } from "@/lib/api/generated";
import { AgentIdentity, type AgentId } from "@/components/agent-identity";
import { BudgetCategoryKey } from "@/components/budget-category-key";
import { DemoDataBadge } from "@/components/demo-data-badge";
import { ApiClientError, deleteTrip, getTrip } from "@/lib/api/client";
import { streamTrip, type AgentEvent } from "@/lib/api/sse";
import { formatMinorUnits } from "@/lib/money";
import { formatLocalDateTime, formatLocalTime } from "@/lib/time";
import { initialTripViewState, reduceEvents, type TripViewState } from "@/lib/events";

type FinalPlan = components["schemas"]["FinalPlan"];
type TripStatus = components["schemas"]["TripStatusResponse"]["status"];
type ConnectionState = "connecting" | "streaming" | "reconnecting";

const agents: AgentId[] = ["manager", "flight", "stay", "activity", "budget"];

function flightZoneLabel(departure: string, arrival: string): string {
  return departure === arrival
    ? `Local time: ${departure}`
    : `Local zones: ${departure} → ${arrival}`;
}

export function TripPage({ tripId }: { tripId: string }) {
  const router = useRouter();
  const [view, setView] = useState<TripViewState>(initialTripViewState);
  const [plan, setPlan] = useState<FinalPlan | null>(null);
  const [status, setStatus] = useState<TripStatus>("queued");
  const [connection, setConnection] = useState<ConnectionState>("connecting");
  const [lastSeen, setLastSeen] = useState<number | null>(null);
  const [retryAfter, setRetryAfter] = useState<string | null>(null);
  const [offline, setOffline] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    const aborter = new AbortController();
    const setNetwork = () => setOffline(!navigator.onLine);
    window.addEventListener("online", setNetwork);
    window.addEventListener("offline", setNetwork);
    setNetwork();

    async function start() {
      try {
        const initial = await getTrip(tripId, { signal: aborter.signal });
        setStatus(initial.status);
        setPlan(initial.final_plan ?? null);
        if (initial.status !== "queued" && initial.status !== "running") return;
        await streamTrip(
          tripId,
          (event: AgentEvent) => {
            setLastSeen(event.seq);
            setStatus((current) => (current === "queued" ? "running" : current));
            setView((current) => reduceEvents(current, event));
            if (event.event_type === "done") {
              const terminal = event.payload?.status;
              if (typeof terminal === "string") setStatus(terminal as TripStatus);
            }
            if (event.event_type === "error" && event.agent === "system") setStatus("failed");
          },
          {
            signal: aborter.signal,
            onConnectionState: (next, seq) => {
              setConnection(next);
              if (next === "streaming") setStatus("running");
              if (seq) setLastSeen(Number(seq));
            },
          },
        );
        const final = await getTrip(tripId, { signal: aborter.signal });
        setStatus(final.status);
        setPlan(final.final_plan ?? null);
      } catch (error) {
        if (aborter.signal.aborted) return;
        if (error instanceof ApiClientError && error.status === 404) {
          setLoadError(
            "This trip is no longer available. It may have been deleted or the link may be incorrect.",
          );
          return;
        }
        if (error instanceof ApiClientError && error.status === 429) {
          setRetryAfter(error.retryAfter ?? "a short while");
          setLoadError("The service is busy right now.");
          return;
        }
        if (!navigator.onLine) setOffline(true);
        else
          setLoadError("We could not reach the planning service. Check the connection and retry.");
      }
    }
    void start();
    return () => {
      aborter.abort();
      window.removeEventListener("online", setNetwork);
      window.removeEventListener("offline", setNetwork);
    };
  }, [tripId]);

  const live = (status === "queued" || status === "running") && !loadError && !offline;
  const shownStatus = offline
    ? "Offline. Reconnect to continue this trip."
    : (loadError ?? statusMessage(status, connection, lastSeen));
  return (
    <main className="mx-auto w-full max-w-7xl space-y-8 px-4 py-8 sm:px-6 sm:py-12">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-sm font-semibold uppercase tracking-[0.18em] text-brass">
            Your travel desk
          </p>
          <h1 className="mt-2 font-serif text-4xl tracking-tight text-ink">
            {tripHeading(status)}
          </h1>
          <p className="mt-2 text-sm text-ink-muted">
            Reference <span className="font-mono">{tripId}</span>
          </p>
        </div>
        <p
          aria-live="polite"
          aria-atomic="true"
          className="rounded-pill border border-line-strong bg-surface px-4 py-2 text-sm font-medium text-ink"
        >
          {shownStatus}
        </p>
      </div>

      {status === "failed" && !loadError && (
        <section className="rounded-lg border border-error-text bg-error-tint p-4 text-error-text">
          <p>{plan?.summary || "The planning run failed. Delete this trip and start again."}</p>
          <button
            type="button"
            className="mt-3 underline"
            onClick={async () => {
              try {
                await deleteTrip(tripId);
                router.push("/trips");
              } catch {
                setLoadError("We could not delete this trip. Please try again.");
              }
            }}
          >
            Delete trip
          </button>
        </section>
      )}

      {live && (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_21rem]">
          <section
            aria-labelledby="crew-heading"
            className="rounded-xl border border-line bg-surface p-5 shadow-sm sm:p-7"
          >
            <h2 id="crew-heading" className="font-serif text-2xl text-ink">
              The crew at work
            </h2>
            <ol className="mt-6 space-y-1">
              {agents.map((agent) => {
                const state = view.agents[agent];
                return (
                  <li
                    key={agent}
                    className="grid gap-2 border-l border-line-strong py-3 pl-4 sm:grid-cols-[minmax(10rem,1fr)_minmax(0,2fr)]"
                  >
                    <AgentIdentity agent={agent} status={state?.status ?? "idle"} />
                    <p className="text-sm text-ink-muted">
                      {state?.latestMessage ??
                        "Ready when the planning round reaches this specialist."}
                    </p>
                  </li>
                );
              })}
            </ol>
            <h2 className="mt-8 font-serif text-xl text-ink">Negotiation notes</h2>
            <Negotiations events={view.events} />
            {view.warnings.length > 0 && <WarningList warnings={view.warnings} />}
          </section>
          <BudgetPanel plan={plan} history={view.budgetHistory} sticky />
        </div>
      )}

      {!live && (
        <TerminalStatus
          status={status}
          plan={plan}
          error={loadError}
          retryAfter={retryAfter}
          offline={offline}
          developmentDetails={
            view.terminalEvent?.event_type === "error" ? view.terminalEvent.payload : undefined
          }
        />
      )}
      {plan && ["completed", "degraded", "over_budget"].includes(status) && (
        <FinishedPlan plan={plan} />
      )}
    </main>
  );
}

function statusMessage(
  status: TripStatus,
  connection: ConnectionState,
  lastSeen: number | null,
): string {
  if (status === "queued") return "Connecting to your planning crew…";
  if (status === "running" && connection === "reconnecting")
    return `Reconnecting${lastSeen ? ` after event ${lastSeen}` : " to the event stream"}…`;
  if (status === "running")
    return connection === "streaming"
      ? "Your crew is planning"
      : "Connecting to your planning crew…";
  return status.replace("_", " ");
}

function BudgetPanel({
  plan,
  history,
  sticky = false,
}: {
  plan: FinalPlan | null;
  history: TripViewState["budgetHistory"];
  sticky?: boolean;
}) {
  const report = plan?.budget_report;
  const latest = history[history.length - 1];
  const currency = report?.currency ?? latest?.currency ?? plan?.currency ?? "INR";
  const totalMinor = report?.total_minor ?? latest?.totalMinor;
  const budgetMinor = report?.budget_minor ?? latest?.budgetMinor;
  const overrunMinor = report?.overrun_minor ?? latest?.overrunMinor;
  const remainingMinor = report?.remaining_minor ?? latest?.remainingMinor;
  const displayHistory = [...new Map(history.map((entry) => [entry.revision, entry])).values()];
  return (
    <aside
      aria-labelledby="budget-panel-heading"
      className={`rounded-xl border border-line bg-surface p-5 shadow-md sm:p-6 ${sticky ? "lg:sticky lg:top-6 lg:self-start" : ""}`}
    >
      <h2 id="budget-panel-heading" className="font-serif text-2xl text-ink">
        Budget
      </h2>
      {totalMinor !== undefined && budgetMinor !== undefined ? (
        <>
          <p className="mt-4 text-sm text-ink-muted">Total used</p>
          <p className="text-3xl font-semibold text-ink">
            {formatMinorUnits(totalMinor, currency)}
          </p>
          <p className="mt-1 text-sm text-ink-muted">
            of {formatMinorUnits(budgetMinor, currency)}
          </p>
          <p
            className={`mt-4 rounded-md px-3 py-2 text-sm font-semibold ${(overrunMinor ?? 0) > 0 ? "bg-warning-tint text-warning-text" : "bg-success-tint text-success-text"}`}
          >
            {(overrunMinor ?? 0) > 0
              ? `${formatMinorUnits(overrunMinor ?? 0, currency)} over budget`
              : `${formatMinorUnits(remainingMinor ?? 0, currency)} remaining`}
          </p>
          <dl className="mt-5 space-y-2 text-sm">
            {(
              [
                ["Flights", report?.flights_minor ?? latest?.actual?.flights_minor],
                ["Stay", report?.stay_minor ?? latest?.actual?.stay_minor],
                ["Activities", report?.activities_minor ?? latest?.actual?.activities_minor],
                [
                  "Living reserve",
                  report?.daily_living_minor ?? latest?.actual?.daily_living_minor,
                ],
              ] as const
            ).map(([name, amount]) => (
              <div key={name} className="flex justify-between gap-4">
                <dt className="text-ink-muted">{name}</dt>
                <dd className="font-medium text-ink">
                  {typeof amount === "number" ? formatMinorUnits(amount, currency) : "—"}
                </dd>
              </div>
            ))}
          </dl>
          <BudgetCategoryKey />
        </>
      ) : (
        <p className="mt-4 text-sm text-ink-muted">
          The backend budget report will appear when the first planning round is checked.
        </p>
      )}
      {displayHistory.length > 0 && (
        <div className="mt-6 border-t border-line pt-4">
          <h3 className="text-sm font-semibold text-ink">Allocation and actual by revision</h3>
          <ol className="mt-3 space-y-4">
            {displayHistory.map((entry) => {
              const currency = entry.currency ?? report?.currency ?? plan?.currency ?? "INR";
              const labels = [
                ["Flights", "flights_minor"],
                ["Stay", "stay_minor"],
                ["Activities", "activities_minor"],
                ["Living reserve", "daily_living_floor_minor"],
              ] as const;
              return (
                <li key={entry.seq} className="rounded-md border border-line bg-canvas p-3">
                  <div className="flex justify-between gap-2 text-sm font-semibold">
                    <span>Revision {entry.revision}</span>
                    <span>{formatMinorUnits(entry.totalMinor, currency)} actual</span>
                  </div>
                  <dl className="mt-2 space-y-1 text-xs">
                    {labels.map(([name, key]) => (
                      <div key={key} className="flex justify-between gap-3">
                        <dt className="text-ink-muted">{name}</dt>
                        <dd>
                          Allocated{" "}
                          {typeof entry.allocation?.[key] === "number"
                            ? formatMinorUnits(entry.allocation[key], currency)
                            : "—"}{" "}
                          · Actual{" "}
                          {typeof entry.actual?.[key] === "number"
                            ? formatMinorUnits(entry.actual[key], currency)
                            : "—"}
                        </dd>
                      </div>
                    ))}
                  </dl>
                </li>
              );
            })}
          </ol>
        </div>
      )}
    </aside>
  );
}

function Negotiations({ events }: { events: AgentEvent[] }) {
  const revisions = events.filter((event) => event.event_type === "revision_issued");
  if (revisions.length === 0)
    return <p className="mt-2 text-sm text-ink-muted">No budget changes requested so far.</p>;
  const checks = events.filter((event) => event.event_type === "budget_checked");
  const currency =
    checks
      .map((event) => event.payload?.currency)
      .find(
        (value): value is "INR" | "USD" | "EUR" | "GBP" | "JPY" =>
          typeof value === "string" && ["INR", "USD", "EUR", "GBP", "JPY"].includes(value),
      ) ?? "INR";
  return (
    <ol className="mt-3 space-y-3">
      {revisions.map((event) => {
        const revision =
          typeof event.payload?.revision_no === "number"
            ? event.payload.revision_no
            : event.revision_no + 1;
        const categories = Array.isArray(event.payload?.targeted_categories)
          ? event.payload.targeted_categories.filter(
              (item): item is string => typeof item === "string",
            )
          : [];
        const before = checks.find((check) => check.revision_no === revision - 1)?.payload
          ?.total_minor;
        const after = checks.find((check) => check.revision_no === revision)?.payload?.total_minor;
        return (
          <li key={event.seq} className="rounded-lg border border-line bg-canvas p-4">
            <h3 className="font-semibold text-ink">Revision {revision}</h3>
            <p className="mt-1 text-sm text-ink-muted">
              {typeof before === "number" ? formatMinorUnits(before, currency) : "Before"}{" "}
              <span aria-hidden="true">→</span>{" "}
              {typeof after === "number"
                ? formatMinorUnits(after, currency)
                : "Awaiting next budget check"}
            </p>
            {categories.length > 0 && (
              <p className="mt-2 text-sm">Adjusted: {categories.join(", ")}</p>
            )}
          </li>
        );
      })}
    </ol>
  );
}

export function TerminalStatus({
  status,
  plan,
  error,
  retryAfter,
  offline,
  developmentDetails,
}: {
  status: TripStatus;
  plan: FinalPlan | null;
  error?: string | null;
  retryAfter?: string | null;
  offline?: boolean;
  developmentDetails?: Record<string, unknown>;
}) {
  if (error || offline)
    return (
      <section
        role="alert"
        className="rounded-xl border border-error-text bg-error-tint p-6 text-error-text"
      >
        <h2 className="font-serif text-2xl">
          {offline
            ? "You are offline"
            : status === "failed"
              ? "Planning stopped"
              : "Trip unavailable"}
        </h2>
        <p className="mt-2">
          {error ?? "Reconnect to continue watching this trip. Your run continues on the server."}
        </p>
        {retryAfter && <p className="mt-2">Try again after {retryAfter} seconds.</p>}
      </section>
    );
  if (status === "infeasible")
    return (
      <section className="rounded-xl border border-warning-text bg-warning-tint p-6 text-warning-text">
        <div className="flex items-center gap-3">
          <CircleAlert aria-hidden="true" />
          <h2 className="font-serif text-2xl">This trip does not fit the budget yet</h2>
        </div>
        <p className="mt-3">
          The minimum estimate is{" "}
          {plan?.feasibility
            ? formatMinorUnits(plan.feasibility.floor_cost_minor, plan.currency)
            : "above your budget"}
          . The shortfall is{" "}
          {plan?.feasibility
            ? formatMinorUnits(plan.feasibility.shortfall_minor, plan.currency)
            : "not available"}
          .
        </p>
        <SuggestionList suggestions={plan?.suggestions ?? plan?.feasibility?.suggestions ?? []} />
      </section>
    );
  if (status === "over_budget") {
    const report = plan?.budget_report;
    return (
      <section className="rounded-xl border border-warning-text bg-warning-tint p-6 text-warning-text">
        <h2 className="font-serif text-2xl">The plan is over budget</h2>
        <p className="mt-3">
          The gap is{" "}
          {report ? formatMinorUnits(report.overrun_minor, report.currency) : "being confirmed"}.
        </p>
        <SuggestionList suggestions={plan?.suggestions ?? []} />
      </section>
    );
  }
  if (status === "degraded")
    return (
      <section className="rounded-xl border border-warning-text bg-warning-tint p-6 text-warning-text">
        <h2 className="font-serif text-2xl">Your plan is ready with a limitation</h2>
        <p className="mt-2">
          One or more specialists could not complete their part. The available itinerary is below.
        </p>
      </section>
    );
  if (status === "completed" && !plan)
    return (
      <section role="status" className="rounded-xl border border-line bg-surface p-6 text-ink">
        <h2 className="font-serif text-2xl">Your crew has finished</h2>
        <p className="mt-2 text-ink-muted">Loading the finished journal from the backend.</p>
      </section>
    );
  if (status === "failed")
    return (
      <section
        role="alert"
        className="rounded-xl border border-error-text bg-error-tint p-6 text-error-text"
      >
        <h2 className="font-serif text-2xl">The planning run could not finish</h2>
        <p className="mt-2">Try starting a new trip.</p>
        {process.env.NODE_ENV === "development" && developmentDetails && (
          <details className="mt-4 rounded-md border border-error-text/40 bg-surface p-3 text-sm text-ink">
            <summary className="cursor-pointer font-semibold">
              Technical details (development only)
            </summary>
            <dl className="mt-3 grid gap-2 sm:grid-cols-[10rem_1fr]">
              {(["stage", "exception_class", "error_code", "status_code", "postgres_code"] as const)
                .filter((key) => {
                  const value = developmentDetails[key];
                  return typeof value === "string" || typeof value === "number";
                })
                .map((key) => (
                  <div key={key} className="contents">
                    <dt className="font-medium">{key.replaceAll("_", " ")}</dt>
                    <dd className="break-all font-mono text-xs">
                      {String(developmentDetails[key])}
                    </dd>
                  </div>
                ))}
            </dl>
          </details>
        )}
      </section>
    );
  return null;
}

function SuggestionList({ suggestions }: { suggestions: string[] }) {
  return suggestions.length ? (
    <ul className="mt-4 list-inside list-disc space-y-1">
      {suggestions.map((item, index) => (
        <li key={`${index}-${item}`}>{item}</li>
      ))}
    </ul>
  ) : (
    <p className="mt-3">Try a larger budget, fewer travelers, or a shorter stay.</p>
  );
}

function tripHeading(status: TripStatus): string {
  const headings: Record<TripStatus, string> = {
    queued: "Your trip is queued",
    running: "Trip in progress",
    completed: "Your plan is ready",
    infeasible: "This trip needs a budget change",
    over_budget: "Your plan is over budget",
    degraded: "Your draft plan is ready",
    failed: "Planning was interrupted",
  };
  return headings[status];
}

function WarningList({
  warnings,
  developmentDetails,
}: {
  warnings: string[];
  developmentDetails?: FinalPlan["development_details"];
}) {
  return (
    <section className="mt-6 rounded-lg border border-warning-text bg-warning-tint p-4 text-warning-text">
      <h2 className="font-semibold">A few things to know</h2>
      <ul className="mt-2 list-inside list-disc space-y-1">
        {warnings.map((warning) => (
          <li key={warning}>{warning}</li>
        ))}
      </ul>
      {process.env.NODE_ENV === "development" && developmentDetails?.length ? (
        <details className="mt-3 text-sm">
          <summary className="cursor-pointer font-medium">
            Technical details (development only)
          </summary>
          <ul className="mt-2 space-y-2">
            {developmentDetails.map((detail, index) => (
              <li key={`${detail.stage}-${index}`}>
                {Object.entries(detail)
                  .filter(([, value]) => value !== null)
                  .map(([key, value]) => (
                    <p key={key}>
                      <span className="font-semibold">{key.replaceAll("_", " ")}:</span>{" "}
                      {String(value)}
                    </p>
                  ))}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </section>
  );
}

export function FinishedPlan({ plan }: { plan: FinalPlan }) {
  return (
    <section
      className="space-y-8 rounded-xl border border-line bg-surface p-5 shadow-sm sm:p-8"
      aria-labelledby="finished-heading"
    >
      <div>
        <p className="text-sm font-semibold uppercase tracking-[0.18em] text-brass">
          Atlas Journal
        </p>
        <h2 id="finished-heading" className="mt-2 font-serif text-4xl text-ink">
          Your {plan.status === "degraded" ? "draft" : "journey"}
        </h2>
        <p className="mt-3 max-w-3xl leading-7 text-ink-muted">{plan.summary}</p>
        {(plan.selected_flight?.source === "mock" ||
          plan.selected_stay?.source === "mock" ||
          plan.day_plans?.some((day) => day.items?.some((item) => item.source === "mock"))) && (
          <p className="mt-4 rounded-lg border border-line-strong bg-canvas px-4 py-3 text-sm font-medium text-ink">
            Prices and places are demo data.
          </p>
        )}
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        {plan.selected_flight && (
          <article className="rounded-lg border border-line bg-canvas p-5">
            <div className="flex items-center gap-2">
              <Plane aria-hidden="true" size={18} />
              <h3 className="font-serif text-xl">Flights</h3>
              <DemoDataBadge source={plan.selected_flight.source} quiet />
            </div>
            <p className="mt-3 font-semibold">
              {plan.selected_flight.airline} · {plan.selected_flight.flight_number}
            </p>
            <p className="mt-1 text-sm text-ink-muted">
              {plan.selected_flight.origin} to {plan.selected_flight.destination}
            </p>
            <div className="mt-4 space-y-4 text-sm">
              <div>
                <h4 className="font-semibold">Outbound</h4>
                <p className="text-ink-muted">
                  {flightZoneLabel(
                    plan.selected_flight.departure_timezone,
                    plan.selected_flight.destination_timezone,
                  )}
                </p>
                <p>
                  Depart{" "}
                  {formatLocalDateTime(
                    plan.selected_flight.depart_at,
                    plan.selected_flight.departure_timezone,
                    false,
                  )}
                </p>
                {plan.selected_flight.arrival_at && (
                  <p>
                    Arrive{" "}
                    {formatLocalDateTime(
                      plan.selected_flight.arrival_at,
                      plan.selected_flight.destination_timezone,
                      false,
                    )}
                  </p>
                )}
              </div>
              <div className="border-t border-line pt-3">
                <h4 className="font-semibold">Return</h4>
                <p className="text-ink-muted">
                  {flightZoneLabel(
                    plan.selected_flight.destination_timezone,
                    plan.selected_flight.departure_timezone,
                  )}
                </p>
                <p>
                  Depart{" "}
                  {formatLocalDateTime(
                    plan.selected_flight.return_at,
                    plan.selected_flight.destination_timezone,
                    false,
                  )}
                </p>
                {plan.selected_flight.return_arrival_at && (
                  <p>
                    Arrive{" "}
                    {formatLocalDateTime(
                      plan.selected_flight.return_arrival_at,
                      plan.selected_flight.departure_timezone,
                      false,
                    )}
                  </p>
                )}
              </div>
            </div>
          </article>
        )}
        {plan.selected_stay && (
          <article className="rounded-lg border border-line bg-canvas p-5">
            <div className="flex items-center gap-2">
              <BedDouble aria-hidden="true" size={18} />
              <h3 className="font-serif text-xl">Stay</h3>
              <DemoDataBadge source={plan.selected_stay.source} quiet />
            </div>
            <p className="mt-3 font-semibold">{plan.selected_stay.name}</p>
            <p className="text-sm text-ink-muted">
              {plan.selected_stay.neighborhood} · {plan.selected_stay.stay_type}
            </p>
            <p className="mt-3 text-sm">
              {formatMinorUnits(plan.selected_stay.total_price_minor, plan.currency)} total
            </p>
          </article>
        )}
      </div>
      {plan.day_plans?.map((day) => (
        <article key={day.day_index} className="border-t border-line pt-6">
          <p className="text-xs font-semibold uppercase tracking-widest text-brass">
            Day {day.day_index} · {day.date}
          </p>
          <h3 className="mt-1 flex flex-wrap items-baseline gap-2 font-serif text-2xl text-ink">
            {day.theme}
            {day.items?.some((item) => item.source === "mock") && (
              <DemoDataBadge source="mock" quiet />
            )}
          </h3>
          <p className="mt-1 text-xs text-ink-muted">Local time: {day.timezone}</p>
          {day.items?.length ? (
            <ol className="mt-4 space-y-3">
              {day.items.map((item) => (
                <li
                  key={item.candidate_id}
                  className="grid gap-2 rounded-lg border border-line bg-canvas p-4 sm:grid-cols-[8rem_1fr_auto]"
                >
                  <p className="font-mono text-sm text-ink-muted">
                    {formatLocalTime(item.start_time, day.timezone, false)}–
                    {formatLocalTime(item.end_time, day.timezone, false)}
                  </p>
                  <div>
                    <h4 className="flex flex-wrap items-center gap-2 font-semibold text-ink">
                      {item.name}
                    </h4>
                    <p className="text-sm text-ink-muted">
                      {item.neighborhood} · {item.notes}
                    </p>
                  </div>
                  <span className="text-sm font-medium">
                    {formatMinorUnits(item.cost_minor, plan.currency)}
                  </span>
                </li>
              ))}
            </ol>
          ) : (
            <p className="mt-3 text-sm text-ink-muted">
              A quieter day to explore at your own pace.
            </p>
          )}
        </article>
      ))}
      {plan.budget_report && <BudgetPanel plan={plan} history={[]} />}
      {plan.warnings && plan.warnings.length > 0 && (
        <WarningList warnings={plan.warnings} developmentDetails={plan.development_details} />
      )}
      {plan.suggestions && plan.suggestions.length > 0 && (
        <SuggestionList suggestions={plan.suggestions} />
      )}
    </section>
  );
}
