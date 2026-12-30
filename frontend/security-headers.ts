function httpOrigin(value: string | undefined): string | undefined {
  try {
    const url = new URL(value ?? "");
    if (["https:", "http:"].includes(url.protocol) && !url.username && !url.password) {
      return url.origin;
    }
  } catch {
    return undefined;
  }
}

export function securityHeaders({
  apiUrl,
  supabaseUrl,
  turnstileEnabled,
  development,
}: {
  apiUrl?: string;
  supabaseUrl?: string;
  turnstileEnabled: boolean;
  development: boolean;
}) {
  const turnstile = "https://challenges.cloudflare.com";
  const connect = new Set(["'self'"]);
  for (const url of [apiUrl ?? "http://127.0.0.1:8000", supabaseUrl]) {
    const origin = httpOrigin(url);
    if (origin) connect.add(origin);
  }
  if (development) connect.add("ws:");
  const policy = [
    "default-src 'self'",
    // Cache Components emit build-time inline scripts. The theme boot script is inline too.
    "script-src 'self' 'unsafe-inline'" +
      (development ? " 'unsafe-eval'" : "") +
      (turnstileEnabled ? " " + turnstile : ""),
    "script-src-attr 'none'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data:",
    "font-src 'self'",
    "connect-src " + [...connect].join(" "),
    "frame-src " + (turnstileEnabled ? turnstile : "'none'"),
    "frame-ancestors 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "object-src 'none'",
  ].join("; ");

  return [
    { key: "Content-Security-Policy", value: policy },
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
    { key: "X-Frame-Options", value: "DENY" },
  ];
}
