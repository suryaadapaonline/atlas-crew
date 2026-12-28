export function DemoDataBadge({ source, quiet = false }: { source: string; quiet?: boolean }) {
  if (source !== "mock") return null;
  return (
    <span
      className={
        quiet
          ? "text-xs font-medium text-ink-muted"
          : "inline-flex items-center rounded-pill border border-line-strong px-2 py-0.5 text-xs font-semibold text-ink-muted"
      }
    >
      {quiet ? (
        <>
          Demo <span className="sr-only">data</span>
        </>
      ) : (
        "Demo data"
      )}
    </span>
  );
}
