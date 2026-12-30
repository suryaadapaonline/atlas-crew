"use client";

import Link from "next/link";
import { LogOut } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { createClient } from "@/lib/supabase/client";

export function AuthHeader() {
  const router = useRouter();
  const [email, setEmail] = useState<string | null>(null);
  const [guest, setGuest] = useState(false);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    try {
      const supabase = createClient();
      void supabase.auth.getSession().then(({ data }) => {
        if (!active) return;
        setEmail(data.session?.user.email ?? null);
        setGuest(data.session?.user.is_anonymous === true);
        setReady(true);
      });
      const { data } = supabase.auth.onAuthStateChange((_event, session) => {
        if (active) {
          setEmail(session?.user.email ?? null);
          setGuest(session?.user.is_anonymous === true);
          setReady(true);
        }
      });
      return () => {
        active = false;
        data.subscription.unsubscribe();
      };
    } catch {
      queueMicrotask(() => {
        if (active) setReady(true);
      });
      return () => {
        active = false;
      };
    }
  }, []);

  async function signOut() {
    setError(null);
    try {
      const supabase = createClient();
      const { error: signOutError } = await supabase.auth.signOut({ scope: "local" });
      if (signOutError)
        setError("Sign out could not contact Supabase. This session was cleared here.");
    } catch {
      setError("Sign out could not contact Supabase. Please retry.");
    }
    setEmail(null);
    setGuest(false);
    router.replace("/");
    router.refresh();
  }

  return (
    <nav
      aria-label="Account"
      className="flex min-h-11 flex-wrap items-center justify-end gap-3 text-sm"
    >
      {!ready ? (
        <span className="text-ink-muted" role="status">
          Loading account
        </span>
      ) : email || guest ? (
        <>
          <Link href="/trips" className="rounded-md px-2 py-2 font-medium text-ink hover:underline">
            My trips
          </Link>
          {guest ? (
            <span className="text-ink-muted">Guest session</span>
          ) : (
            <span
              className="hidden max-w-48 truncate text-ink-muted sm:inline"
              title={email ?? undefined}
            >
              {email}
            </span>
          )}
          <button
            type="button"
            onClick={() => void signOut()}
            className="inline-flex min-h-10 items-center gap-2 rounded-md border border-border-strong px-3 font-medium text-ink hover:bg-canvas"
          >
            <LogOut aria-hidden="true" size={16} />
            Sign out
          </button>
        </>
      ) : (
        <>
          <Link href="/login" className="rounded-md px-3 py-2 font-medium text-ink hover:underline">
            Log in
          </Link>
          <Link
            href="/signup"
            className="inline-flex min-h-10 items-center rounded-md border border-primary-bg bg-primary-bg px-3 font-semibold text-primary-text"
          >
            Sign up
          </Link>
        </>
      )}
      {error && (
        <span role="alert" className="sr-only">
          {error}
        </span>
      )}
    </nav>
  );
}
