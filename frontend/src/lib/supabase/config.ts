export const supabaseConfigurationMessage =
  "Authentication configuration problem: set NEXT_PUBLIC_SUPABASE_URL and NEXT_PUBLIC_SUPABASE_ANON_KEY, then restart Next.js.";

function missingConfigurationMessage(missing: string[]): string {
  if (missing.length === 0) return supabaseConfigurationMessage;
  return `Authentication configuration problem: ${missing.join(" and ")} ${missing.length === 1 ? "is" : "are"} missing or empty. Set ${missing.join(" and ")} in frontend/.env.local, then restart Next.js.`;
}

export class SupabaseConfigurationError extends Error {
  readonly missing: string[];

  constructor(missing: string[], detail?: string) {
    super(detail ?? missingConfigurationMessage(missing));
    this.name = "SupabaseConfigurationError";
    this.missing = missing;
  }
}

export function readSupabasePublicConfig(): { url: string; anonKey: string } {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL?.trim() ?? "";
  const anonKey = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY?.trim() ?? "";
  const missing = [
    ...(!url ? ["NEXT_PUBLIC_SUPABASE_URL"] : []),
    ...(!anonKey ? ["NEXT_PUBLIC_SUPABASE_ANON_KEY"] : []),
  ];
  if (missing.length > 0) {
    throw new SupabaseConfigurationError(missing);
  }
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    throw new SupabaseConfigurationError(
      ["NEXT_PUBLIC_SUPABASE_URL"],
      "Authentication configuration problem: NEXT_PUBLIC_SUPABASE_URL must be a valid HTTP or HTTPS URL.",
    );
  }
  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
    throw new SupabaseConfigurationError(
      ["NEXT_PUBLIC_SUPABASE_URL"],
      "Authentication configuration problem: NEXT_PUBLIC_SUPABASE_URL must be a valid HTTP or HTTPS URL.",
    );
  }
  return { url: url.replace(/\/$/, ""), anonKey };
}

export function getSupabaseConfigurationMessage(): string | null {
  try {
    readSupabasePublicConfig();
    return null;
  } catch (error) {
    return error instanceof Error ? error.message : supabaseConfigurationMessage;
  }
}
