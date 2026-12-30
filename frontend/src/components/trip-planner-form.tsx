"use client";

import {
  cloneElement,
  isValidElement,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactElement,
  type ReactNode,
} from "react";
import { useRouter } from "next/navigation";
import { createTrip, describeApiFailure } from "@/lib/api/client";
import {
  toTripRequest,
  validateTripForm,
  type TripFormErrors,
  type TripFormField,
  type TripFormValues,
} from "@/lib/trip-form";
import { PrimaryButton } from "@/components/primary-button";

const initialValues: TripFormValues = {
  origin: "",
  destination: "",
  startDate: "",
  endDate: "",
  travelers: "1",
  budget: "",
  currency: "INR",
  pace: "balanced",
  interests: [],
  stayType: "any",
  priorityCategory: "",
  dietaryNotes: "",
  mobilityNotes: "",
};

function localToday(): string {
  const now = new Date();
  const year = now.getFullYear();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export function TripPlannerForm() {
  const router = useRouter();
  const [today, setToday] = useState("");
  const [values, setValues] = useState(initialValues);
  const [errors, setErrors] = useState<TripFormErrors>({});
  const [interestDraft, setInterestDraft] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [useGemini, setUseGemini] = useState(false);
  const [requestError, setRequestError] = useState<string | null>(null);
  const idempotency = useRef<{ fingerprint: string; key: string } | null>(null);

  useEffect(() => {
    const todayTimer = window.setTimeout(() => setToday(localToday()), 0);
    return () => window.clearTimeout(todayTimer);
  }, []);

  function update<K extends TripFormField>(field: K, value: TripFormValues[K]) {
    setValues((current) => ({ ...current, [field]: value }));
    setErrors((current) => ({ ...current, [field]: undefined }));
  }

  function addInterest() {
    const interest = interestDraft.trim().toLowerCase();
    if (interest && !values.interests.includes(interest))
      update("interests", [...values.interests, interest]);
    setInterestDraft("");
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextErrors = validateTripForm(values, localToday());
    setErrors(nextErrors);
    setRequestError(null);
    if (Object.keys(nextErrors).length > 0) {
      const first = Object.keys(nextErrors)[0];
      const field = document.getElementById(first);
      field?.scrollIntoView({ block: "center" });
      field?.focus();
      return;
    }
    setSubmitting(true);
    try {
      const request = toTripRequest(values);
      const llmMode = useGemini ? "gemini" : "fake";
      const fingerprint = JSON.stringify({ request, llmMode });
      if (!idempotency.current || idempotency.current.fingerprint !== fingerprint) {
        idempotency.current = { fingerprint, key: crypto.randomUUID() };
      }
      const result = await createTrip(request, {
        idempotencyKey: idempotency.current.key,
        llmMode,
      });
      router.push(`/trips/${encodeURIComponent(result.trip_id)}`);
    } catch (error) {
      setRequestError(describeApiFailure(error));
    } finally {
      setSubmitting(false);
    }
  }

  const inputClass =
    "min-h-11 w-full rounded-md border border-border-strong bg-surface px-3 text-ink";
  return (
    <form onSubmit={submit} noValidate className="space-y-8">
      {Object.values(errors).some(Boolean) && (
        <div
          role="alert"
          className="rounded-md border border-error-text bg-error-tint p-3 text-error-text"
        >
          <p>Please correct the following fields.</p>
          <ul>
            {Object.entries(errors)
              .filter(([, message]) => message)
              .map(([field, message]) => (
                <li key={field}>
                  <a href={`#${field}`} className="underline">
                    {message}
                  </a>
                </li>
              ))}
          </ul>
        </div>
      )}
      <section className="grid gap-5 sm:grid-cols-2" aria-labelledby="route-heading">
        <h2 id="route-heading" className="font-serif text-2xl text-ink sm:col-span-2">
          Your route
        </h2>
        <Field id="origin" label="Starting city" error={errors.origin}>
          <input
            id="origin"
            autoComplete="address-level2"
            className={inputClass}
            value={values.origin}
            onChange={(e) => update("origin", e.target.value)}
            aria-invalid={Boolean(errors.origin)}
          />
        </Field>
        <Field id="destination" label="Destination" error={errors.destination}>
          <input
            id="destination"
            autoComplete="off"
            className={inputClass}
            value={values.destination}
            onChange={(e) => update("destination", e.target.value)}
            aria-invalid={Boolean(errors.destination)}
          />
        </Field>
        <Field id="startDate" label="Depart on" error={errors.startDate}>
          <input
            id="startDate"
            type="date"
            min={today || undefined}
            className={inputClass}
            value={values.startDate}
            onChange={(e) => update("startDate", e.target.value)}
            aria-invalid={Boolean(errors.startDate)}
          />
        </Field>
        <Field id="endDate" label="Return on" error={errors.endDate}>
          <input
            id="endDate"
            type="date"
            min={values.startDate || undefined}
            className={inputClass}
            value={values.endDate}
            onChange={(e) => update("endDate", e.target.value)}
            aria-invalid={Boolean(errors.endDate)}
          />
        </Field>
      </section>

      <section className="grid gap-5 sm:grid-cols-2" aria-labelledby="budget-heading">
        <h2 id="budget-heading" className="font-serif text-2xl text-ink sm:col-span-2">
          Budget and pace
        </h2>
        <Field id="budget" label="Total budget" error={errors.budget}>
          <div className="flex min-w-0 gap-2">
            <select
              aria-label="Currency"
              className="min-h-11 w-24 min-w-24 shrink-0 rounded-md border border-border-strong bg-surface px-3 text-ink"
              value={values.currency}
              onChange={(e) => update("currency", e.target.value as TripFormValues["currency"])}
            >
              {(["INR", "USD", "EUR", "GBP", "JPY"] as const).map((currency) => (
                <option key={currency}>{currency}</option>
              ))}
            </select>
            <input
              id="budget"
              inputMode="decimal"
              placeholder="29,000.00"
              className="min-h-11 min-w-20 flex-1 rounded-md border border-border-strong bg-surface px-3 text-ink"
              value={values.budget}
              onChange={(e) => update("budget", e.target.value)}
              aria-invalid={Boolean(errors.budget)}
              aria-describedby={errors.budget ? "budget-error" : undefined}
            />
          </div>
        </Field>
        <Field id="travelers" label="Travelers" error={errors.travelers}>
          <input
            id="travelers"
            type="number"
            min={1}
            max={12}
            step={1}
            className={inputClass}
            value={values.travelers}
            onChange={(e) => update("travelers", e.target.value)}
            aria-invalid={Boolean(errors.travelers)}
          />
        </Field>
        <Field id="pace" label="Travel pace">
          <select
            id="pace"
            className={inputClass}
            value={values.pace}
            onChange={(e) => update("pace", e.target.value as TripFormValues["pace"])}
          >
            <option value="relaxed">Relaxed</option>
            <option value="balanced">Balanced</option>
            <option value="packed">Packed</option>
          </select>
        </Field>
        <Field id="stayType" label="Stay type">
          <select
            id="stayType"
            className={inputClass}
            value={values.stayType}
            onChange={(e) => update("stayType", e.target.value as TripFormValues["stayType"])}
          >
            {(["any", "hostel", "boutique", "hotel", "resort", "apartment"] as const).map(
              (stay) => (
                <option key={stay} value={stay}>
                  {stay === "any" ? "Any stay" : stay[0].toUpperCase() + stay.slice(1)}
                </option>
              ),
            )}
          </select>
        </Field>
        <Field id="priorityCategory" label="Priority category">
          <select
            id="priorityCategory"
            className={inputClass}
            value={values.priorityCategory}
            onChange={(e) =>
              update("priorityCategory", e.target.value as TripFormValues["priorityCategory"])
            }
          >
            <option value="">No priority</option>
            <option value="flights">Flights</option>
            <option value="stay">Stay</option>
            <option value="activities">Activities</option>
          </select>
        </Field>
        <Field
          id="interests"
          label="Interests"
          hint="Add a few interests to help the activity specialist."
        >
          <div className="flex gap-2">
            <input
              id="interests"
              className={inputClass}
              value={interestDraft}
              aria-describedby="interests-hint"
              onChange={(e) => setInterestDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  addInterest();
                }
              }}
            />
            <button
              type="button"
              onClick={addInterest}
              className="min-h-11 w-20 min-w-20 justify-center rounded-md border border-border-strong px-3 font-medium text-ink"
            >
              Add
            </button>
          </div>
          {values.interests.length > 0 && (
            <ul className="mt-2 flex flex-wrap gap-2" aria-label="Selected interests">
              {values.interests.map((interest) => (
                <li key={interest}>
                  <button
                    type="button"
                    className="rounded-pill border border-line-strong px-3 py-1 text-sm"
                    onClick={() =>
                      update(
                        "interests",
                        values.interests.filter((item) => item !== interest),
                      )
                    }
                  >
                    {interest} <span aria-hidden="true">×</span>
                    <span className="sr-only">, remove</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </Field>
      </section>

      <section className="grid gap-5 sm:grid-cols-2" aria-labelledby="notes-heading">
        <h2 id="notes-heading" className="font-serif text-2xl text-ink sm:col-span-2">
          Travel notes
        </h2>
        <Field
          id="dietaryNotes"
          label="Dietary notes"
          error={errors.dietaryNotes}
          hint="Optional, up to 240 characters."
        >
          <textarea
            id="dietaryNotes"
            maxLength={240}
            rows={3}
            className={inputClass}
            value={values.dietaryNotes}
            onChange={(e) => update("dietaryNotes", e.target.value)}
            aria-invalid={Boolean(errors.dietaryNotes)}
          />
        </Field>
        <Field
          id="mobilityNotes"
          label="Mobility notes"
          error={errors.mobilityNotes}
          hint="Optional, up to 240 characters."
        >
          <textarea
            id="mobilityNotes"
            maxLength={240}
            rows={3}
            className={inputClass}
            value={values.mobilityNotes}
            onChange={(e) => update("mobilityNotes", e.target.value)}
            aria-invalid={Boolean(errors.mobilityNotes)}
          />
        </Field>
      </section>

      {process.env.NEXT_PUBLIC_ENABLE_GEMINI === "true" && (
        <label className="flex items-center gap-2 text-sm font-medium text-ink">
          <input
            type="checkbox"
            checked={useGemini}
            onChange={(event) => setUseGemini(event.target.checked)}
            disabled={submitting}
          />
          AI mode (Gemini)
        </label>
      )}
      {requestError && (
        <p
          role="alert"
          className="rounded-md border border-error-text bg-error-tint p-3 text-error-text"
        >
          {requestError}
        </p>
      )}
      <div className="flex flex-wrap items-center justify-between gap-4 border-t border-line pt-6">
        <p className="max-w-xl text-sm text-ink-muted">
          Your budget is sent to the planner in the trip currency. The plan will show the totals
          returned by the backend.
        </p>
        <PrimaryButton type="submit" disabled={submitting}>
          {submitting ? "Starting your crew…" : "Build my trip"}
        </PrimaryButton>
      </div>
    </form>
  );
}

function Field({
  id,
  label,
  error,
  hint,
  children,
}: {
  id: string;
  label: string;
  error?: string;
  hint?: string;
  children: ReactNode;
}) {
  const descriptionId = error ? `${id}-error` : hint ? `${id}-hint` : undefined;
  const describedChild = isValidElement(children)
    ? cloneElement(children as ReactElement<{ "aria-describedby"?: string }>, {
        "aria-describedby": descriptionId,
      })
    : children;
  return (
    <div className="grid content-start gap-1.5">
      <label htmlFor={id} className="text-sm font-semibold text-ink">
        {label}
      </label>
      {describedChild}
      {hint && (
        <p id={`${id}-hint`} className="text-sm text-ink-muted">
          {hint}
        </p>
      )}
      {error && (
        <p id={`${id}-error`} className="text-sm text-error-text">
          {error}
        </p>
      )}
    </div>
  );
}
