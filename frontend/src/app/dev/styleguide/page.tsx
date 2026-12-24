import { notFound } from "next/navigation";
import type { ReactNode } from "react";
import { AgentIdentity, type AgentStatus } from "@/components/agent-identity";
import { BudgetCategoryKey } from "@/components/budget-category-key";
import { DemoDataBadge } from "@/components/demo-data-badge";
import { PrimaryButton } from "@/components/primary-button";
import { formatMinorUnits } from "@/lib/money";

const agentStates: AgentStatus[] = ["idle", "working", "complete", "error"];
const swatches = [
  { name: "canvas", className: "bg-canvas" },
  { name: "surface", className: "bg-surface" },
  { name: "surface-raised", className: "bg-surface-raised" },
  { name: "forest", className: "bg-forest" },
  { name: "brass", className: "bg-brass" },
] as const;

export default function StyleguidePage() {
  if (process.env.NODE_ENV === "production") notFound();

  return (
    <main className="mx-auto w-full max-w-7xl space-y-10 px-6 pb-20 pt-10">
      <header>
        <p className="text-sm font-semibold uppercase tracking-[0.18em] text-brass">
          Development only
        </p>
        <h1 className="mt-3 font-serif text-4xl tracking-tight text-ink">Atlas Crew styleguide</h1>
        <p className="mt-3 max-w-2xl text-ink-muted">
          Token previews, control states, and reusable component samples. This route returns 404 in
          production.
        </p>
      </header>

      <div className="grid gap-6 lg:grid-cols-2">
        <ThemePanel theme="light" title="Light · Atlas Journal">
          <TokenSwatches />
          <Controls />
          <AgentStates />
          <BudgetCategoryKey />
          <SamplePrice />
        </ThemePanel>
        <ThemePanel theme="dark" title="Dark · Atlas Journal">
          <TokenSwatches />
          <Controls />
          <AgentStates />
          <BudgetCategoryKey />
          <SamplePrice />
        </ThemePanel>
      </div>
    </main>
  );
}

function ThemePanel({
  theme,
  title,
  children,
}: {
  theme: "light" | "dark";
  title: string;
  children: ReactNode;
}) {
  return (
    <section
      data-theme={theme}
      className="space-y-7 rounded-xl border border-line-strong bg-canvas p-6 text-ink"
    >
      <h2 className="font-serif text-2xl">{title}</h2>
      {children}
    </section>
  );
}

function TokenSwatches() {
  return (
    <div>
      <h3 className="mb-3 text-sm font-semibold text-ink">Color tokens</h3>
      <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        {swatches.map(({ name, className }) => (
          <li
            key={name}
            className="overflow-hidden rounded-lg border border-line-strong bg-surface"
          >
            <span className={`block h-12 ${className}`} aria-hidden="true" />
            <span className="block px-3 py-2 text-xs font-medium">{name}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Controls() {
  return (
    <div className="space-y-4">
      <h3 className="text-sm font-semibold text-ink">Buttons and controls</h3>
      <div className="flex flex-wrap items-center gap-3">
        <PrimaryButton>Plan a trip</PrimaryButton>
        <button
          type="button"
          className="min-h-11 rounded-md border border-border-strong bg-surface px-4 py-2 text-sm font-medium text-ink"
        >
          Secondary action
        </button>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="grid gap-1.5 text-sm font-medium text-ink">
          Destination
          <input
            type="text"
            defaultValue="Goa"
            className="min-h-11 rounded-md border border-border-strong bg-surface px-3 text-ink"
          />
        </label>
        <label className="grid gap-1.5 text-sm font-medium text-ink">
          Travel pace
          <select
            defaultValue="balanced"
            className="min-h-11 rounded-md border border-border-strong bg-surface px-3 text-ink"
          >
            <option value="relaxed">Relaxed</option>
            <option value="balanced">Balanced</option>
            <option value="packed">Packed</option>
          </select>
        </label>
        <label className="grid gap-1.5 text-sm font-medium text-ink sm:col-span-2">
          Start date
          <input
            type="date"
            defaultValue="2027-01-10"
            className="min-h-11 rounded-md border border-border-strong bg-surface px-3 text-ink"
          />
        </label>
      </div>
    </div>
  );
}

function AgentStates() {
  return (
    <div>
      <h3 className="mb-3 text-sm font-semibold text-ink">Agent identity · icon, label, status</h3>
      <ul className="space-y-3 rounded-lg border border-line bg-surface p-4">
        {agentStates.map((status) => (
          <li key={status}>
            <AgentIdentity agent="flight" status={status} />
          </li>
        ))}
      </ul>
    </div>
  );
}

function SamplePrice() {
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-lg border border-line bg-surface p-4">
      <span className="text-sm text-ink-muted">Example backend-supplied amount</span>
      <strong className="text-ink">{formatMinorUnits(278900, "INR")}</strong>
      <DemoDataBadge source="mock" />
    </div>
  );
}
