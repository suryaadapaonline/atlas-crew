import { Suspense, type ReactNode } from "react";
import { redirect } from "next/navigation";
import { connection } from "next/server";
import { createClient } from "@/lib/supabase/server";

export default function ProtectedTripsLayout({ children }: { children: ReactNode }) {
  return (
    <Suspense
      fallback={
        <main className="mx-auto w-full max-w-7xl px-4 py-12 sm:px-6">
          <p role="status" className="rounded-xl border border-line bg-surface p-6 text-ink">
            Checking your session…
          </p>
        </main>
      }
    >
      <RequireTripSession>{children}</RequireTripSession>
    </Suspense>
  );
}

async function RequireTripSession({ children }: { children: ReactNode }) {
  // Supabase checks token expiry against the clock. Do that after a request arrives.
  await connection();
  try {
    const supabase = await createClient();
    const { data, error } = await supabase.auth.getClaims();
    if (!error && data?.claims?.sub) return children;
  } catch {
    // Configuration/network failures redirect to the public login screen below.
  }
  redirect("/login?next=%2Ftrips&message=session-required");
}
