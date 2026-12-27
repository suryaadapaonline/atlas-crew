import Link from "next/link";
import { AuthForm } from "@/components/auth-form";
import { safeNextPath } from "@/lib/auth/redirect";

export const instant = false;

export default async function SignupPage({
  searchParams,
}: {
  searchParams: Promise<{ next?: string }>;
}) {
  const params = await searchParams;
  return (
    <main className="mx-auto w-full max-w-xl px-4 py-10 sm:px-6 sm:py-16">
      <section className="rounded-xl border border-line bg-surface p-6 shadow-md sm:p-9">
        <p className="text-sm font-semibold uppercase tracking-[0.18em] text-brass">
          Start your journal
        </p>
        <h1 className="mt-2 font-serif text-4xl text-ink">Create an account</h1>
        <p className="mt-3 text-ink-muted">Save your plans and return to them whenever you like.</p>
        <div className="mt-7">
          <AuthForm mode="signup" nextPath={safeNextPath(params.next, "/trips/new")} />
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
