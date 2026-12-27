const localOrigin = "https://atlas-crew.invalid";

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

export function loginPathForCurrentPage(pathname: string, search = "", message?: string): string {
  const next = safeNextPath(`${pathname}${search}`, "/trips");
  const params = new URLSearchParams({ next });
  if (message) params.set("message", message);
  return `/login?${params.toString()}`;
}
