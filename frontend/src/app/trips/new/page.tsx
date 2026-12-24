import { TripPlannerForm } from "@/components/trip-planner-form";

export default function NewTripPage() {
  return (
    <main className="mx-auto w-full max-w-5xl px-4 py-10 sm:px-6 sm:py-14">
      <header className="mb-8 max-w-2xl">
        <p className="text-sm font-semibold uppercase tracking-[0.18em] text-brass">
          A considered itinerary, together
        </p>
        <h1 className="mt-3 font-serif text-4xl tracking-tight text-ink">
          Where would you like to go?
        </h1>
        <p className="mt-3 leading-7 text-ink-muted">
          Tell your crew what matters. Specialists will shape a route, stay, and daily plan around
          your budget.
        </p>
      </header>
      <section className="rounded-xl border border-line bg-surface p-5 shadow-sm sm:p-8">
        <TripPlannerForm />
      </section>
    </main>
  );
}
