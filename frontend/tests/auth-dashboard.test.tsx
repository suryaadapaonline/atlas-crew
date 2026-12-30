// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import LoginPage from "@/app/login/page";
import { AuthForm } from "@/components/auth-form";
import { DemoButton } from "@/components/demo-button";
import { SavedTripsDashboard } from "@/components/saved-trips-dashboard";

const { auth, router, listTrips, deleteTrip, navigateAfterSignIn } = vi.hoisted(() => ({
  auth: {
    signUp: vi.fn(),
    signInWithPassword: vi.fn(),
    signInAnonymously: vi.fn(),
    getSession: vi.fn(),
  },
  router: { replace: vi.fn(), refresh: vi.fn() },
  listTrips: vi.fn(),
  deleteTrip: vi.fn(),
  navigateAfterSignIn: vi.fn(),
}));

vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/lib/supabase/client", () => ({ createClient: () => ({ auth }) }));
vi.mock("@/lib/auth/redirect", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/auth/redirect")>();
  return { ...actual, navigateAfterSignIn };
});
vi.mock("@/lib/api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api/client")>();
  return { ...actual, listTrips, deleteTrip };
});

const trip = {
  trip_id: "saved-1",
  origin: "Bengaluru",
  destination: "Goa",
  start_date: "2027-01-10",
  end_date: "2027-01-14",
  status: "completed" as const,
  budget_minor: 2_900_000,
  total_cost_minor: 2_750_000,
  currency: "INR" as const,
  created_at: "2026-12-25T12:00:00Z",
};

afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
});
beforeEach(() => {
  vi.clearAllMocks();
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "https://test.supabase.co");
  vi.stubEnv("NEXT_PUBLIC_SUPABASE_ANON_KEY", "test-anon-key");
  auth.signUp.mockResolvedValue({
    data: { session: null },
    error: null,
  });
  auth.signInWithPassword.mockResolvedValue({ error: { message: "Invalid login credentials" } });
  auth.getSession.mockResolvedValue({ data: { session: null } });
  auth.signInAnonymously.mockResolvedValue({ data: { session: {} }, error: null });
  listTrips.mockResolvedValue({ items: [], offset: 0, limit: 12 });
  deleteTrip.mockResolvedValue(undefined);
});

describe("demo sign-in", () => {
  it("creates an anonymous session and navigates to the planner", async () => {
    render(<DemoButton />);
    fireEvent.click(screen.getByRole("button", { name: "Try the demo" }));
    await waitFor(() => expect(navigateAfterSignIn).toHaveBeenCalledWith("/trips/new"));
    expect(auth.signInAnonymously).toHaveBeenCalledTimes(1);
  });

  it("keeps an existing session", async () => {
    auth.getSession.mockResolvedValueOnce({ data: { session: {} } });
    render(<DemoButton />);
    fireEvent.click(screen.getByRole("button", { name: "Try the demo" }));
    await waitFor(() => expect(navigateAfterSignIn).toHaveBeenCalled());
    expect(auth.signInAnonymously).not.toHaveBeenCalled();
  });

  it("shows a safe message when guest sign-in is rate limited", async () => {
    auth.signInAnonymously.mockResolvedValueOnce({ error: { status: 429, message: "raw error" } });
    render(<DemoButton />);
    fireEvent.click(screen.getByRole("button", { name: "Try the demo" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(
      /Too many demo sign-in attempts/,
    );
    expect(navigateAfterSignIn).not.toHaveBeenCalled();
  });
});

describe("auth page interactions", () => {
  it("shows the verification reason in collapsed development details", async () => {
    vi.stubEnv("NODE_ENV", "development");
    const searchParams = Promise.resolve({ message: "session-expired", reason: "unknown_kid" });
    render(await LoginPage({ searchParams }));
    const summary = screen.getByText("Technical details (development only)");
    expect(summary.closest("details")?.open).toBe(false);
    expect(screen.getByText(/unknown_kid/)).toBeTruthy();
  });

  it.each([
    ["production", "unknown_kid"],
    ["development", "arbitrary-value"],
  ] as const)("omits unsafe technical details in %s", async (env, reason) => {
    vi.stubEnv("NODE_ENV", env);
    const searchParams = Promise.resolve({ message: "session-expired", reason });
    render(await LoginPage({ searchParams }));
    expect(screen.queryByText(/Technical details/)).toBeNull();
    expect(document.body.textContent).not.toContain(reason);
  });

  it("shows a configuration problem and blocks auth calls when a required public env is empty", () => {
    vi.stubEnv("NEXT_PUBLIC_SUPABASE_URL", "");
    render(<AuthForm mode="signup" />);
    expect(screen.getByRole("alert").textContent).toContain(
      "NEXT_PUBLIC_SUPABASE_URL is missing or empty",
    );
    expect(screen.getByRole("button", { name: "Create account" }).hasAttribute("disabled")).toBe(
      true,
    );
    expect(auth.signUp).not.toHaveBeenCalled();
  });

  it("shows and associates invalid login feedback with the password field", async () => {
    const user = userEvent.setup();
    render(<AuthForm mode="login" />);
    await user.type(screen.getByLabelText("Email"), "traveler@example.com");
    await user.type(screen.getByLabelText("Password"), "incorrect-password");
    await user.click(screen.getByRole("button", { name: "Log in" }));
    expect(await screen.findByText("Email or password was not recognized.")).toBeTruthy();
    expect(screen.getByLabelText("Password").getAttribute("aria-invalid")).toBe("true");
    expect(router.replace).not.toHaveBeenCalled();
  });

  it("shows the confirmation-required signup state", async () => {
    const user = userEvent.setup();
    auth.signUp.mockResolvedValueOnce({ data: { session: null }, error: null });
    render(<AuthForm mode="signup" />);
    await user.type(screen.getByLabelText("Email"), "traveler@example.com");
    await user.type(screen.getByLabelText("Password"), "A-strong-password-42");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByRole("heading", { name: "Check your email" })).toBeTruthy();
    expect(screen.getByText(/traveler@example.com/)).toBeTruthy();
  });

  it("redirects immediately when signup returns a session", async () => {
    const user = userEvent.setup();
    auth.signUp.mockResolvedValueOnce({ data: { session: { access_token: "test" } }, error: null });
    render(<AuthForm mode="signup" nextPath="/trips/new" />);
    await user.type(screen.getByLabelText("Email"), "traveler@example.com");
    await user.type(screen.getByLabelText("Password"), "A-strong-password-42");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith("/trips/new"));
    expect(router.refresh).toHaveBeenCalledOnce();
  });
});

describe("saved trips dashboard", () => {
  it("renders the empty state", async () => {
    render(<SavedTripsDashboard />);
    expect(
      await screen.findByRole("heading", { name: /journal starts with a destination/i }),
    ).toBeTruthy();
  });

  it("renders a saved trip and the backend-provided budget and total", async () => {
    listTrips.mockResolvedValueOnce({ items: [trip], offset: 0, limit: 12 });
    render(<SavedTripsDashboard />);
    expect(await screen.findByRole("heading", { name: "Goa" })).toBeTruthy();
    expect(screen.getByText("₹29,000.00")).toBeTruthy();
    expect(screen.getByText("₹27,500.00")).toBeTruthy();
    expect(screen.getByText("completed")).toBeTruthy();
  });

  it("shows a retryable load error", async () => {
    listTrips.mockRejectedValueOnce(new Error("offline"));
    render(<SavedTripsDashboard />);
    expect(await screen.findByRole("heading", { name: "Trips did not load" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });

  it("opens a focusable confirmation dialog and deletes only after confirmation", async () => {
    const user = userEvent.setup();
    listTrips.mockResolvedValueOnce({ items: [trip], offset: 0, limit: 12 });
    render(<SavedTripsDashboard />);
    await user.click(await screen.findByRole("button", { name: "Delete trip to Goa" }));
    const dialog = screen.getByRole("dialog", { name: "Delete this saved trip?" });
    expect(dialog).toBeTruthy();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Keep trip" }));
    expect(deleteTrip).not.toHaveBeenCalled();
    await user.click(screen.getByRole("button", { name: "Delete trip" }));
    await waitFor(() => expect(deleteTrip).toHaveBeenCalledWith("saved-1"));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(
      await screen.findByRole("heading", { name: /journal starts with a destination/i }),
    ).toBeTruthy();
  });

  it("cancels deletion with Escape", async () => {
    const user = userEvent.setup();
    listTrips.mockResolvedValueOnce({ items: [trip], offset: 0, limit: 12 });
    render(<SavedTripsDashboard />);
    await user.click(await screen.findByRole("button", { name: "Delete trip to Goa" }));
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(deleteTrip).not.toHaveBeenCalled();
  });

  it("keeps keyboard focus inside the delete confirmation", async () => {
    const user = userEvent.setup();
    listTrips.mockResolvedValueOnce({ items: [trip], offset: 0, limit: 12 });
    render(<SavedTripsDashboard />);
    await user.click(await screen.findByRole("button", { name: "Delete trip to Goa" }));
    const dialog = screen.getByRole("dialog");
    const keepButton = screen.getByRole("button", { name: "Keep trip" });
    const deleteButton = screen.getByRole("button", { name: "Delete trip" });
    fireEvent.keyDown(dialog, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(deleteButton);
    fireEvent.keyDown(dialog, { key: "Tab" });
    expect(document.activeElement).toBe(keepButton);
  });
});
