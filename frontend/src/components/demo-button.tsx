"use client";

import { useRef, useState } from "react";
import { captchaSiteKey, Captcha } from "@/components/captcha";
import { navigateAfterSignIn } from "@/lib/auth/redirect";
import { createClient } from "@/lib/supabase/client";
import { getSupabaseConfigurationMessage } from "@/lib/supabase/config";

export function DemoButton({ nextPath = "/trips/new" }: { nextPath?: string }) {
  const inFlight = useRef(false);
  const [busy, setBusy] = useState(false);
  const [showChallenge, setShowChallenge] = useState(false);
  const [captchaToken, setCaptchaToken] = useState<string>();
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState<string | null>(null);

  async function startDemo() {
    if (inFlight.current) return;
    setError(null);
    const configurationError = getSupabaseConfigurationMessage();
    if (configurationError) {
      setError(configurationError);
      return;
    }
    inFlight.current = true;
    setBusy(true);
    try {
      const { auth } = createClient();
      const { data } = await auth.getSession();
      if (!data.session) {
        if (captchaSiteKey && !captchaToken) {
          setShowChallenge(true);
          return;
        }
        const result = await auth.signInAnonymously({ options: { captchaToken } });
        if (result.error || !result.data.session) {
          setError(
            result.error?.status === 429
              ? "Too many demo sign-in attempts. Wait a moment and try again."
              : "The demo is unavailable right now. Try again or log in.",
          );
          return;
        }
      }
      navigateAfterSignIn(nextPath);
    } catch {
      setError("Could not start a guest session. Check your connection and try again.");
    } finally {
      inFlight.current = false;
      setBusy(false);
      if (captchaToken) {
        setCaptchaToken(undefined);
        setAttempt((count) => count + 1);
      }
    }
  }

  return (
    <div className="space-y-2">
      {showChallenge && <Captcha onToken={setCaptchaToken} attempt={attempt} />}
      <button
        type="button"
        onClick={() => void startDemo()}
        disabled={busy || (showChallenge && !captchaToken)}
        className="inline-flex min-h-11 items-center rounded-md border border-border-strong bg-surface px-5 py-2.5 font-semibold text-ink hover:bg-canvas disabled:opacity-60"
      >
        {busy ? "Starting demo…" : "Try the demo"}
      </button>
      {error && (
        <p role="alert" className="text-sm text-error-text">
          {error}
        </p>
      )}
    </div>
  );
}
