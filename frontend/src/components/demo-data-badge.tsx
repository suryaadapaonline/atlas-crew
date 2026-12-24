export function DemoDataBadge({ source }: { source: string }) {
  if (source !== "mock") return null;
  return (
    <span className="inline-flex items-center rounded-pill border border-line-strong px-2 py-0.5 text-xs font-semibold text-ink-muted">
      Demo data
    </span>
  );
}
