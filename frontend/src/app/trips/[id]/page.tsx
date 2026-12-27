import { Suspense } from "react";
import { TripPage } from "@/components/trip-page";

export const instant = false;

export default function TripRoute({ params }: { params: Promise<{ id: string }> }) {
  return (
    <Suspense fallback={<TripConnecting />}>
      <TripRouteContent params={params} />
    </Suspense>
  );
}

async function TripRouteContent({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <TripPage tripId={id} />;
}

function TripConnecting() {
  return (
    <main className="mx-auto w-full max-w-7xl px-4 py-12 sm:px-6">
      <p
        role="status"
        aria-live="polite"
        className="rounded-xl border border-line bg-surface p-6 text-ink"
      >
        Connecting to your planning crew…
      </p>
    </main>
  );
}
