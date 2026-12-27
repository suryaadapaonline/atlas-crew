import type { ReactNode } from "react";
import { redirect } from "next/navigation";
import { createClient } from "@/lib/supabase/server";

export const instant = false;

export default async function ProtectedTripsLayout({ children }: { children: ReactNode }) {
  try {
    const supabase = await createClient();
    const { data, error } = await supabase.auth.getClaims();
    if (!error && data?.claims?.sub) return children;
  } catch {
    // Configuration/network failures redirect to the public login screen below.
  }
  redirect("/login?next=%2Ftrips&message=session-required");
}
