"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { ArrowRight, LoaderCircle, Plus, Trash2 } from "lucide-react";
import { ApiClientError, deleteTrip, listTrips, type TripListResult } from "@/lib/api/client";
import { formatMinorUnits } from "@/lib/money";

type SavedTrip = TripListResult["items"][number];
const pageSize = 12;

function formatTripDate(value: string): string {
  return new Intl.DateTimeFormat("en", {
    dateStyle: "medium",
    timeZone: "UTC",
  }).format(new Date(`${value}T00:00:00Z`));
}

function formatCreatedDate(value: string | null | undefined): string {
  if (!value) return "Recently saved";
  const date = new Date(value);
  return Number.isNaN(date.valueOf())
    ? "Recently saved"
    : new Intl.DateTimeFormat("en", { dateStyle: "medium" }).format(date);
}

function statusLabel(status: SavedTrip["status"]): string {
  return status.replaceAll("_", " ");
}

function TripCard({ trip, onDelete }: { trip: SavedTrip; onDelete: (trip: SavedTrip) => void }) {
  return (
    <li className="rounded-xl border border-line bg-surface p-5 shadow-sm sm:p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <p className="text-sm font-semibold uppercase tracking-[0.15em] text-brass">
            {trip.origin}
          </p>
          <h2 className="mt-1 font-serif text-2xl text-ink">{trip.destination}</h2>
          <p className="mt-2 text-sm text-ink-muted">
            {formatTripDate(trip.start_date)} – {formatTripDate(trip.end_date)}
          </p>
        </div>
        <span className="rounded-pill border border-border-strong bg-canvas px-3 py-1 text-sm font-medium capitalize text-ink">
          {statusLabel(trip.status)}
        </span>
      </div>
      <dl className="mt-5 grid gap-3 border-t border-line pt-4 text-sm sm:grid-cols-2">
        <div>
          <dt className="text-ink-muted">Budget</dt>
          <dd className="mt-1 font-semibold text-ink">
            {formatMinorUnits(trip.budget_minor, trip.currency)}
          </dd>
        </div>
        <div>
          <dt className="text-ink-muted">Current total</dt>
          <dd className="mt-1 font-semibold text-ink">
            {trip.total_cost_minor === null || trip.total_cost_minor === undefined
              ? "Not available yet"
              : formatMinorUnits(trip.total_cost_minor, trip.currency)}
          </dd>
        </div>
        <div>
          <dt className="text-ink-muted">Saved</dt>
          <dd className="mt-1 text-ink">{formatCreatedDate(trip.created_at)}</dd>
        </div>
      </dl>
      <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
        <Link
          href={`/trips/${encodeURIComponent(trip.trip_id)}`}
          className="inline-flex min-h-11 items-center gap-2 rounded-md border border-primary-bg bg-primary-bg px-4 font-semibold text-primary-text focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        >
          Open trip <ArrowRight aria-hidden="true" size={17} />
        </Link>
        <button
          type="button"
          aria-haspopup="dialog"
          aria-label={`Delete trip to ${trip.destination}`}
          onClick={() => onDelete(trip)}
          className="inline-flex min-h-11 items-center gap-2 rounded-md border border-border-strong px-4 font-medium text-ink hover:bg-canvas focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        >
          <Trash2 aria-hidden="true" size={16} /> Delete
        </button>
      </div>
    </li>
  );
}

export function DeleteTripDialog({
  trip,
  deleting,
  error,
  onCancel,
  onConfirm,
}: {
  trip: SavedTrip;
  deleting: boolean;
  error: string | null;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const dialog = useRef<HTMLDivElement>(null);
  const cancelButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    cancelButton.current?.focus();
    return () => previous?.focus();
  }, []);

  function trapFocus(event: KeyboardEvent<HTMLDivElement>) {
    if (event.key === "Escape" && !deleting) {
      event.preventDefault();
      onCancel();
      return;
    }
    if (event.key !== "Tab") return;
    const controls = dialog.current?.querySelectorAll<HTMLElement>(
      'button:not([disabled]), a[href], input:not([disabled]), [tabindex]:not([tabindex="-1"])',
    );
    if (!controls?.length) return;
    const first = controls[0];
    const last = controls[controls.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }

  return (
    <div
      className="fixed inset-0 z-modal grid place-items-center bg-black/60 p-4"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget && !deleting) onCancel();
      }}
    >
      <div
        ref={dialog}
        role="dialog"
        aria-modal="true"
        aria-labelledby="delete-trip-title"
        aria-describedby="delete-trip-description"
        onKeyDown={trapFocus}
        className="w-full max-w-lg rounded-xl border border-line bg-surface p-6 text-ink shadow-lg sm:p-8"
      >
        <h2 id="delete-trip-title" className="font-serif text-2xl">
          Delete this saved trip?
        </h2>
        <p id="delete-trip-description" className="mt-3 text-ink-muted">
          Your trip to {trip.destination} and its saved history will be removed. This cannot be
          undone.
        </p>
        {error && (
          <p role="alert" className="mt-4 text-sm text-error-text">
            {error}
          </p>
        )}
        <div className="mt-6 flex flex-wrap justify-end gap-3">
          <button
            ref={cancelButton}
            type="button"
            disabled={deleting}
            onClick={onCancel}
            className="min-h-11 rounded-md border border-border-strong px-4 font-medium text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
          >
            Keep trip
          </button>
          <button
            type="button"
            disabled={deleting}
            onClick={onConfirm}
            className="inline-flex min-h-11 items-center gap-2 rounded-md border border-error-text bg-error-tint px-4 font-semibold text-error-text focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
          >
            {deleting && (
              <LoaderCircle
                aria-hidden="true"
                size={16}
                className="animate-spin motion-reduce:animate-none"
              />
            )}
            {deleting ? "Deleting…" : "Delete trip"}
          </button>
        </div>
      </div>
    </div>
  );
}

export function SavedTripsDashboard() {
  const [items, setItems] = useState<SavedTrip[]>([]);
  const [offset, setOffset] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<SavedTrip | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  async function loadPage(nextOffset = 0) {
    setError(null);
    if (nextOffset === 0) setLoading(true);
    else setLoadingMore(true);
    try {
      const page = await listTrips({ offset: nextOffset, limit: pageSize });
      setItems((current) => (nextOffset === 0 ? page.items : [...current, ...page.items]));
      setOffset(nextOffset + page.items.length);
      setHasMore(page.items.length === pageSize);
    } catch (caught) {
      if (caught instanceof ApiClientError && caught.status === 404)
        setError("Your saved trips are not available right now.");
      else setError("We could not load your trips. Check your connection and retry.");
    } finally {
      setLoading(false);
      setLoadingMore(false);
    }
  }

  useEffect(() => {
    const initialLoad = window.setTimeout(() => void loadPage(), 0);
    return () => window.clearTimeout(initialLoad);
  }, []);

  async function confirmDelete() {
    if (!selected) return;
    setDeleting(true);
    setDeleteError(null);
    try {
      await deleteTrip(selected.trip_id);
      setItems((current) => current.filter((trip) => trip.trip_id !== selected.trip_id));
      setSelected(null);
    } catch {
      setDeleteError(
        "We could not delete this trip. It is still in your saved trips; retry when ready.",
      );
    } finally {
      setDeleting(false);
    }
  }

  return (
    <main className="mx-auto w-full max-w-7xl px-4 py-8 sm:px-6 sm:py-12">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-sm font-semibold uppercase tracking-[0.18em] text-brass">
            Your travel journal
          </p>
          <h1 className="mt-2 font-serif text-4xl text-ink">My trips</h1>
          <p className="mt-2 text-ink-muted">Saved plans, ready when you are.</p>
        </div>
        <Link
          href="/trips/new"
          className="inline-flex min-h-11 items-center gap-2 rounded-md border border-primary-bg bg-primary-bg px-4 font-semibold text-primary-text focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        >
          <Plus aria-hidden="true" size={18} /> Plan a trip
        </Link>
      </header>

      {loading && (
        <div
          role="status"
          aria-live="polite"
          className="mt-8 rounded-xl border border-line bg-surface p-6 text-ink-muted"
        >
          Loading your saved trips…
        </div>
      )}
      {!loading && error && (
        <section
          role="alert"
          className="mt-8 rounded-xl border border-error-text bg-error-tint p-6 text-error-text"
        >
          <h2 className="font-serif text-2xl">Trips did not load</h2>
          <p className="mt-2">{error}</p>
          <button
            type="button"
            onClick={() => void loadPage()}
            className="mt-4 min-h-11 rounded-md border border-error-text px-4 font-semibold"
          >
            Try again
          </button>
        </section>
      )}
      {!loading && !error && items.length === 0 && (
        <section className="mt-8 rounded-xl border border-line bg-surface p-8 text-center shadow-sm sm:p-12">
          <h2 className="font-serif text-3xl text-ink">Your journal starts with a destination</h2>
          <p className="mx-auto mt-3 max-w-lg text-ink-muted">
            Set your route, dates, and budget. Your crew will shape a plan you can come back to.
          </p>
          <Link
            href="/trips/new"
            className="mt-6 inline-flex min-h-11 items-center rounded-md border border-primary-bg bg-primary-bg px-5 font-semibold text-primary-text"
          >
            Plan your first trip
          </Link>
        </section>
      )}
      {!loading && !error && items.length > 0 && (
        <>
          <ul className="mt-8 grid gap-4 lg:grid-cols-2">
            {items.map((trip) => (
              <TripCard
                key={trip.trip_id}
                trip={trip}
                onDelete={(item) => {
                  setDeleteError(null);
                  setSelected(item);
                }}
              />
            ))}
          </ul>
          {hasMore && (
            <div className="mt-7 text-center">
              <button
                type="button"
                disabled={loadingMore}
                onClick={() => void loadPage(offset)}
                className="min-h-11 rounded-md border border-border-strong bg-surface px-5 font-semibold text-ink"
              >
                {loadingMore ? "Loading…" : "Load more trips"}
              </button>
            </div>
          )}
        </>
      )}
      {selected && (
        <DeleteTripDialog
          trip={selected}
          deleting={deleting}
          error={deleteError}
          onCancel={() => setSelected(null)}
          onConfirm={() => void confirmDelete()}
        />
      )}
    </main>
  );
}
