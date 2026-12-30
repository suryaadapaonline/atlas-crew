"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { safeNextPath } from "@/lib/auth/redirect";
import { mapAuthError, passwordRules, signupNeedsConfirmation } from "@/lib/auth/errors";
import { validateAuthInput } from "@/lib/auth/validation";
import { createClient } from "@/lib/supabase/client";
import { getSupabaseConfigurationMessage } from "@/lib/supabase/config";
import { PrimaryButton } from "@/components/primary-button";
import { Captcha, captchaSiteKey } from "@/components/captcha";
import { DemoButton } from "@/components/demo-button";
import type { AuthMode } from "@/lib/auth/types";

type FieldErrors = Partial<Record<"email" | "password", string>>;

export function AuthForm({
  mode,
  nextPath = "/trips",
  notice,
  reason,
}: {
  mode: AuthMode;
  nextPath?: string;
  notice?: string;
  reason?: string;
}) {
  const router = useRouter();
  const destination = safeNextPath(nextPath, mode === "signup" ? "/trips/new" : "/trips");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [confirmationEmail, setConfirmationEmail] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [captchaToken, setCaptchaToken] = useState<string>();
  const [captchaAttempt, setCaptchaAttempt] = useState(0);
  const configurationError = getSupabaseConfigurationMessage();
  const isSignup = mode === "signup";

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);
    setConfirmationEmail(null);
    if (configurationError) {
      setFormError(configurationError);
      return;
    }
    if (captchaSiteKey && !captchaToken) {
      setFormError("Complete the security check to continue.");
      return;
    }
    const nextErrors = validateAuthInput(mode, email, password);
    if (isSignup && nextErrors.password === "Use at least 8 characters.")
      nextErrors.password = `${nextErrors.password} ${passwordRules.slice(1).join(" ")}`;
    setFieldErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) {
      document.getElementById(nextErrors.email ? "auth-email" : "auth-password")?.focus();
      return;
    }

    setSubmitting(true);
    try {
      const supabase = createClient();
      if (isSignup) {
        const { data, error } = await supabase.auth.signUp({
          email: email.trim(),
          password,
          options: {
            captchaToken,
            emailRedirectTo: `${window.location.origin}/login?next=${encodeURIComponent(destination)}`,
          },
        });
        if (error) {
          logAuthFailure(error);
          const mapped = mapAuthError(error);
          if (mapped.kind === "email-exists") setFieldErrors({ email: mapped.message });
          else if (mapped.kind === "weak-password") setFieldErrors({ password: mapped.message });
          else setFormError(mapped.message);
          return;
        }
        if (signupNeedsConfirmation(data.session)) {
          setConfirmationEmail(email.trim());
          return;
        }
      } else {
        const { error } = await supabase.auth.signInWithPassword({
          email: email.trim(),
          password,
          options: { captchaToken },
        });
        if (error) {
          logAuthFailure(error);
          const mapped = mapAuthError(error);
          if (mapped.kind === "invalid-credentials") setFieldErrors({ password: mapped.message });
          else setFormError(mapped.message);
          return;
        }
      }
      router.replace(destination);
      router.refresh();
    } catch (error) {
      logAuthFailure(error);
      setFormError(
        mapAuthError(
          error instanceof Error
            ? { name: error.name, message: error.message }
            : { message: "network error" },
        ).message,
      );
    } finally {
      setSubmitting(false);
      if (captchaSiteKey) {
        setCaptchaToken(undefined);
        setCaptchaAttempt((count) => count + 1);
      }
    }
  }

  if (confirmationEmail) {
    return (
      <section
        className="rounded-xl border border-info-text bg-info-tint p-6 text-info-text"
        role="status"
      >
        <h2 className="font-serif text-2xl">Check your email</h2>
        <p className="mt-2">
          We sent a confirmation link to <strong>{confirmationEmail}</strong>. Confirm your address,
          then log in to continue.
        </p>
        <Link
          className="mt-5 inline-flex min-h-11 items-center font-semibold underline"
          href="/login"
        >
          Go to log in
        </Link>
      </section>
    );
  }

  return (
    <form onSubmit={submit} noValidate className="space-y-5">
      {configurationError && (
        <p
          role="alert"
          className="rounded-lg border border-error-text bg-error-tint p-3 text-sm text-error-text"
        >
          {configurationError}
        </p>
      )}
      {notice && (
        <div className="rounded-lg border border-info-text bg-info-tint p-3 text-sm text-info-text">
          <p role="status">{notice}</p>
          {reason && (
            <details className="mt-2">
              <summary className="cursor-pointer font-semibold">
                Technical details (development only)
              </summary>
              <p className="mt-2">Verification failed with reason code {reason}.</p>
            </details>
          )}
        </div>
      )}
      {formError && (
        <p
          role="alert"
          className="rounded-lg border border-error-text bg-error-tint p-3 text-sm text-error-text"
        >
          {formError}
        </p>
      )}
      <div>
        <label htmlFor="auth-email" className="mb-1 block text-sm font-medium text-ink">
          Email
        </label>
        <input
          id="auth-email"
          type="email"
          autoComplete="email"
          required
          disabled={Boolean(configurationError)}
          className="min-h-11 w-full rounded-md border border-border-strong bg-surface px-3 text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
          value={email}
          onChange={(event) => {
            setEmail(event.target.value);
            setFieldErrors((current) => ({ ...current, email: undefined }));
          }}
          aria-invalid={Boolean(fieldErrors.email)}
          aria-describedby={fieldErrors.email ? "auth-email-error" : undefined}
        />
        {fieldErrors.email && (
          <p id="auth-email-error" className="mt-1 text-sm text-error-text">
            {fieldErrors.email}
          </p>
        )}
      </div>
      <div>
        <label htmlFor="auth-password" className="mb-1 block text-sm font-medium text-ink">
          Password
        </label>
        <input
          id="auth-password"
          type="password"
          autoComplete={isSignup ? "new-password" : "current-password"}
          required
          disabled={Boolean(configurationError)}
          className="min-h-11 w-full rounded-md border border-border-strong bg-surface px-3 text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
          value={password}
          onChange={(event) => {
            setPassword(event.target.value);
            setFieldErrors((current) => ({ ...current, password: undefined }));
          }}
          aria-invalid={Boolean(fieldErrors.password)}
          aria-describedby={
            [
              isSignup ? "password-rules" : null,
              fieldErrors.password ? "auth-password-error" : null,
            ]
              .filter(Boolean)
              .join(" ") || undefined
          }
        />
        {fieldErrors.password && (
          <p id="auth-password-error" className="mt-1 text-sm text-error-text">
            {fieldErrors.password}
          </p>
        )}
        {isSignup && (
          <ul id="password-rules" className="mt-2 list-disc space-y-1 pl-5 text-sm text-ink-muted">
            {passwordRules.map((rule) => (
              <li key={rule}>{rule}</li>
            ))}
          </ul>
        )}
      </div>
      <Captcha onToken={setCaptchaToken} attempt={captchaAttempt} />
      <PrimaryButton type="submit" disabled={submitting || Boolean(configurationError)}>
        {submitting ? "Please wait…" : isSignup ? "Create account" : "Log in"}
      </PrimaryButton>
      {!isSignup && <DemoButton nextPath={destination} />}
      <p className="text-sm text-ink-muted">
        {isSignup ? "Already have an account? " : "New to Atlas Crew? "}
        <Link className="font-semibold text-ink underline" href={isSignup ? "/login" : "/signup"}>
          {isSignup ? "Log in" : "Create an account"}
        </Link>
      </p>
    </form>
  );
}

function logAuthFailure(error: unknown): void {
  if (process.env.NODE_ENV !== "development") return;
  const value =
    typeof error === "object" && error !== null ? (error as Record<string, unknown>) : {};
  const rawMessage = typeof value.message === "string" ? value.message : "Unknown auth error";
  const message = rawMessage
    .replace(/Bearer\s+\S+/gi, "Bearer [redacted]")
    .replace(/\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b/g, "[redacted token]")
    .replace(/([?&](?:apikey|access_token|refresh_token|token)=)[^&\s]+/gi, "$1[redacted]");
  console.error("[Atlas Crew] Supabase auth request failed", {
    name: typeof value.name === "string" ? value.name : "AuthError",
    code: typeof value.code === "string" ? value.code : undefined,
    status: typeof value.status === "number" ? value.status : undefined,
    message,
  });
}
