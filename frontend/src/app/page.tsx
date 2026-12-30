import Link from "next/link";
import { ArrowRight, Compass, Plane, Sparkles } from "lucide-react";
import { DemoButton } from "@/components/demo-button";

export default function Home() {
  return (
    <main className="mx-auto w-full max-w-7xl px-4 py-14 sm:px-6 sm:py-24">
      <section className="grid items-center gap-12 lg:grid-cols-[1.2fr_0.8fr]">
        <div className="max-w-3xl">
          <p className="text-sm font-semibold uppercase tracking-[0.18em] text-brass">
            Atlas Crew AI · Thoughtful travel, planned together
          </p>
          <h1 className="mt-5 font-serif text-5xl leading-[1.08] tracking-tight text-ink sm:text-6xl">
            A better trip starts with a good crew.
          </h1>
          <p className="mt-6 max-w-2xl text-lg leading-8 text-ink-muted">
            Bring your dates, budget, and the things you love. A team of travel specialists turns
            them into a considered plan you can follow day by day.
          </p>
          <div className="mt-8 flex flex-wrap items-start gap-3">
            <Link
              href="/trips/new"
              className="inline-flex min-h-11 items-center justify-center rounded-md border border-primary-bg bg-primary-bg px-5 py-2.5 font-semibold text-primary-text shadow-sm transition-colors duration-fast ease-standard hover:brightness-110"
            >
              Plan your trip <ArrowRight aria-hidden="true" className="ml-2" size={18} />
            </Link>
            <DemoButton />
          </div>
        </div>
        <div className="rounded-xl border border-line bg-surface p-6 shadow-md sm:p-8">
          <p className="text-sm font-semibold uppercase tracking-[0.16em] text-brass">
            One plan, many perspectives
          </p>
          <ol className="mt-6 space-y-5">
            <li className="flex gap-4">
              <span className="grid size-11 shrink-0 place-items-center rounded-lg border border-line bg-canvas text-brand-foreground">
                <Compass aria-hidden="true" />
              </span>
              <div>
                <h2 className="font-serif text-xl text-ink">Your priorities lead</h2>
                <p className="mt-1 text-sm leading-6 text-ink-muted">
                  Pace, interests, and practical needs shape the route.
                </p>
              </div>
            </li>
            <li className="flex gap-4">
              <span className="grid size-11 shrink-0 place-items-center rounded-lg border border-line bg-canvas text-brand-foreground">
                <Plane aria-hidden="true" />
              </span>
              <div>
                <h2 className="font-serif text-xl text-ink">Specialists compare the pieces</h2>
                <p className="mt-1 text-sm leading-6 text-ink-muted">
                  Flights, stays, and activities are planned in parallel.
                </p>
              </div>
            </li>
            <li className="flex gap-4">
              <span className="grid size-11 shrink-0 place-items-center rounded-lg border border-line bg-canvas text-brand-foreground">
                <Sparkles aria-hidden="true" />
              </span>
              <div>
                <h2 className="font-serif text-xl text-ink">The budget stays grounded</h2>
                <p className="mt-1 text-sm leading-6 text-ink-muted">
                  See the backend’s final totals and what each day holds.
                </p>
              </div>
            </li>
          </ol>
        </div>
      </section>
    </main>
  );
}
