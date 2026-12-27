export type AuthErrorKind =
  | "invalid-credentials"
  | "email-exists"
  | "weak-password"
  | "rate-limited"
  | "network"
  | "configuration"
  | "unknown";

export interface AuthErrorLike {
  message?: string;
  code?: string;
  status?: number;
  name?: string;
}

export interface MappedAuthError {
  kind: AuthErrorKind;
  message: string;
}

export const passwordRules = [
  "Use at least 8 characters.",
  "Avoid common or previously exposed passwords.",
  "Your Supabase project may enforce additional password rules.",
] as const;

export function mapAuthError(error: AuthErrorLike): MappedAuthError {
  const code = (error.code ?? "").toLowerCase();
  const message = (error.message ?? "").toLowerCase();
  if (code === "invalid_api_key" || message.includes("invalid api key")) {
    return {
      kind: "configuration",
      message:
        "Authentication configuration problem: Supabase rejected NEXT_PUBLIC_SUPABASE_ANON_KEY. Check the public anon/publishable key in frontend/.env.local and restart Next.js.",
    };
  }
  if (
    error.name === "SupabaseConfigurationError" ||
    code === "supabase_configuration_missing" ||
    message.includes("supabase browser configuration is missing")
  ) {
    return {
      kind: "configuration",
      message:
        "Authentication configuration problem: set NEXT_PUBLIC_SUPABASE_URL and NEXT_PUBLIC_SUPABASE_ANON_KEY, then restart Next.js.",
    };
  }
  if (error.status === 429 || code.includes("rate") || message.includes("rate limit")) {
    return { kind: "rate-limited", message: "Too many attempts. Wait a moment and try again." };
  }
  if (
    code.includes("user_already_exists") ||
    code.includes("email_exists") ||
    message.includes("already registered") ||
    message.includes("already exists")
  ) {
    return {
      kind: "email-exists",
      message: "An account with this email already exists. Log in instead.",
    };
  }
  if (
    code === "email_address_invalid" ||
    (code === "validation_failed" && message.includes("email")) ||
    (error.status === 400 && message.includes("invalid email"))
  ) {
    return { kind: "unknown", message: "Enter a valid email address and try again." };
  }
  if (code === "signup_disabled" || code === "signups_not_allowed") {
    return {
      kind: "unknown",
      message: "New accounts are currently disabled for this project. Contact the project owner.",
    };
  }
  if (code === "email_not_confirmed") {
    return {
      kind: "invalid-credentials",
      message: "Confirm your email address before logging in, then try again.",
    };
  }
  if (code === "user_banned") {
    return {
      kind: "unknown",
      message: "This account is unavailable. Contact the project owner for help.",
    };
  }
  if (code.includes("weak_password") || message.includes("password should be")) {
    return {
      kind: "weak-password",
      message: `Choose a stronger password. ${passwordRules.join(" ")}`,
    };
  }
  if (
    code.includes("invalid_credentials") ||
    message.includes("invalid login credentials") ||
    message.includes("invalid credentials")
  ) {
    return { kind: "invalid-credentials", message: "Email or password was not recognized." };
  }
  if (error.name === "TypeError" || message.includes("fetch") || message.includes("network")) {
    return {
      kind: "network",
      message: "We could not reach sign-in. Check your connection and retry.",
    };
  }
  return { kind: "unknown", message: "We could not complete that request. Try again." };
}

export function signupNeedsConfirmation(session: unknown): boolean {
  return session === null || session === undefined;
}
