import type { AuthMode } from "@/lib/auth/types";

export interface AuthFieldErrors {
  email?: string;
  password?: string;
}

export function validateAuthInput(
  mode: AuthMode,
  email: string,
  password: string,
): AuthFieldErrors {
  const errors: AuthFieldErrors = {};
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim()))
    errors.email = "Enter a valid email address.";
  if (!password) errors.password = "Enter your password.";
  else if (mode === "signup" && password.length < 8) errors.password = "Use at least 8 characters.";
  return errors;
}
