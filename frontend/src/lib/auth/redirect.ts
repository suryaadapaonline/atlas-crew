const localOrigin = "https://atlas-crew.invalid";

const rejectionReasons = new Set([
  "expired",
  "not_yet_valid",
  "bad_signature",
  "unknown_kid",
  "jwks_fetch_failed",
  "invalid_issuer",
  "invalid_audience",
  "missing_sub",
  "unsupported_algorithm",
  "malformed_token",
]);

export function developmentAuthReason(value: unknown): string | undefined {
  if (process.env.NODE_ENV !== "development") return undefined;
  return typeof value === "string" && rejectionReasons.has(value) ? value : undefined;
}

export function safeNextPath(value: string | null | undefined, fallback = "/trips"): string {
  if (!value || !value.startsWith("/") || value.startsWith("//")) return fallback;
  try {
    const parsed = new URL(value, localOrigin);
    if (parsed.origin !== localOrigin || parsed.username || parsed.password) return fallback;
    return `${parsed.pathname}${parsed.search}${parsed.hash}`;
  } catch {
    return fallback;
  }
}

export function loginPathForCurrentPage(
  pathname: string,
  search = "",
  message?: string,
  reason?: unknown,
): string {
  const next = safeNextPath(`${pathname}${search}`, "/trips");
  const params = new URLSearchParams({ next });
  if (message) params.set("message", message);
  const safeReason = developmentAuthReason(reason);
  if (safeReason) params.set("reason", safeReason);
  return `/login?${params.toString()}`;
}

export function navigateAfterSignIn(nextPath: string) {
  // The production router may have prefetched a redirect before the session existed.
  window.location.replace(safeNextPath(nextPath, "/trips/new"));
}
