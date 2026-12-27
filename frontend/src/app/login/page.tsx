import Link from "next/link";
import { AuthForm } from "@/components/auth-form";
import { developmentAuthReason, safeNextPath } from "@/lib/auth/redirect";

export const instant = false;

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ next?: string; message?: string; reason?: string | string[] }>;
}) {
  const params = await searchParams;
  const reason =
    params.message === "session-expired" ? developmentAuthReason(params.reason) : undefined;
  const notice =
    params.message === "session-expired"
      ? reason && reason !== "expired"
        ? "We could not verify your session. Log in again to continue."
        : "Your session expired. Log in again to continue."
      : params.message === "session-required"
        ? "Log in to open your trips."
        : params.message === "auth-unavailable"
          ? "Authentication is not configured yet. Check the local Supabase settings."
          : undefined;
  return (
    <main className="mx-auto w-full max-w-xl px-4 py-10 sm:px-6 sm:py-16">
      <section className="rounded-xl border border-line bg-surface p-6 shadow-md sm:p-9">
        <p className="text-sm font-semibold uppercase tracking-[0.18em] text-brass">Welcome back</p>
        <h1 className="mt-2 font-serif text-4xl text-ink">Log in to Atlas Crew</h1>
        <p className="mt-3 text-ink-muted">Your saved plans are waiting in your travel journal.</p>
        <div className="mt-7">
          <AuthForm
            mode="login"
            nextPath={safeNextPath(params.next, "/trips")}
            notice={notice}
            reason={reason}
          />
        </div>
      </section>
      <p className="mt-5 text-center text-sm text-ink-muted">
        <Link href="/" className="font-medium text-ink underline">
          Back to Atlas Crew
        </Link>
      </p>
    </main>
  );
}
