type BudgetCategory = "flights" | "stay" | "activities" | "living";

const categories: Array<{ id: BudgetCategory; label: string }> = [
  { id: "flights", label: "Flights" },
  { id: "stay", label: "Stay" },
  { id: "activities", label: "Activities" },
  { id: "living", label: "Living reserve" },
];

/** Labels always accompany the color and pattern so the meter never relies on hue alone. */
export function BudgetCategoryKey() {
  return (
    <ul className="flex flex-wrap gap-x-5 gap-y-2" aria-label="Budget categories">
      {categories.map(({ id, label }) => (
        <li key={id} className="inline-flex items-center gap-2 text-sm text-ink">
          <span
            aria-hidden="true"
            className="size-3 rounded-sm border border-line-strong"
            style={{
              backgroundColor: `var(--meter-${id})`,
              backgroundImage: `var(--meter-${id}-pattern)`,
              backgroundSize: id === "activities" ? "6px 6px" : undefined,
            }}
          />
          {label}
        </li>
      ))}
    </ul>
  );
}
