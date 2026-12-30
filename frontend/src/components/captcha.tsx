"use client";

import Script from "next/script";
import { useEffect, useRef, useState } from "react";

type Turnstile = {
  render(
    element: HTMLElement,
    options: {
      sitekey: string;
      callback: (token: string) => void;
      "expired-callback": () => void;
      "error-callback": () => void;
    },
  ): string;
  remove(id: string): void;
};

export const captchaSiteKey = process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY?.trim();

export function Captcha({
  onToken,
  attempt,
}: {
  onToken: (token: string | undefined) => void;
  attempt: number;
}) {
  const [ready, setReady] = useState(false);
  const [error, setError] = useState(false);
  const container = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const api = (window as Window & { turnstile?: Turnstile }).turnstile;
    if (!ready || !api || !container.current || !captchaSiteKey) return;
    const id = api.render(container.current, {
      sitekey: captchaSiteKey,
      callback: (token) => {
        setError(false);
        onToken(token);
      },
      "expired-callback": () => onToken(undefined),
      "error-callback": () => {
        onToken(undefined);
        setError(true);
      },
    });
    return () => api.remove(id);
  }, [ready, onToken, attempt]);

  if (!captchaSiteKey) return null;
  return (
    <div>
      <Script
        src="https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit"
        onReady={() => setReady(true)}
        onError={() => setError(true)}
      />
      <div ref={container} />
      {error && <p role="alert">Security check unavailable. Reload the page and try again.</p>}
    </div>
  );
}
