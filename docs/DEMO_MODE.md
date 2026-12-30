# Demo mode setup

1. Apply the repo migrations, including the guest trip cap, and run the backend with REPOSITORY=supabase. Keep the RLS policies from the existing migrations. Enable Anonymous Sign-Ins under Authentication in Supabase. Configure [Auth CAPTCHA](https://supabase.com/docs/guides/auth/auth-captcha) with Cloudflare Turnstile for a public demo and build the frontend with NEXT_PUBLIC_TURNSTILE_SITE_KEY set to the public site key. Supabase holds the CAPTCHA secret. Review the Auth endpoint rate limits as well. See the [anonymous sign-in guide](https://supabase.com/docs/guides/auth/auth-anonymous).
2. Set ENV=production and API_CORS_ORIGINS to a JSON array with the exact frontend origins, including scheme and any nondefault port. An empty array allows no cross-origin browser access. Set NEXT_PUBLIC_API_BASE_URL and NEXT_PUBLIC_SUPABASE_URL to the actual HTTPS URLs before building the frontend. Update Supabase's Site URL and allowed redirect URLs to include the frontend origin and its login callback.
3. If using a trusted reverse proxy, configure API_TRUSTED_PROXY_COUNT to the number of trusted proxy hops that append to X-Forwarded-For. Restrict access to the backend to that proxy path and use Uvicorn with --no-proxy-headers so the app receives the original peer address. Leave the count at zero for direct access.
4. Keep LLM_MODE=fake and PROVIDER_MODE=mock for the public demo. To offer Gemini, set LLM_MODE=gemini and GEMINI_API_KEY on the backend, configure GEMINI_USAGE_DB on a writable persistent volume, and rebuild with NEXT_PUBLIC_ENABLE_GEMINI=true. Set GEMINI_DISABLED=true and restart the backend to disable Gemini. A restart interrupts in-flight work.

Defaults allow 30 trip submissions per minute per user, 60 per minute per IP, four concurrent runs, a 32 KiB request body, and five saved trips per guest. The Gemini defaults are 24 attempts per run, 48 per user per UTC day, and 200 across the backend per UTC day. Use one backend instance with one worker for the in-process limits and replay buffer. The usage database is instance-wide and has no cross-host coordination.

The finished plan labels sample prices and places using provider provenance. Anonymous sign-out or loss of the browser session can make guest trips inaccessible. To keep guest storage bounded over time, review trips older than seven days and schedule cleanup through a database administrator if the retention policy permits it. For example, the following SQL deletes old terminal trips still owned by anonymous accounts. Run a SELECT with the same join and conditions before scheduling any deletion.

~~~sql
delete from public.trips as trip
using auth.users as owner
where owner.id = trip.user_id
  and owner.is_anonymous
  and trip.created_at < now() - interval '7 days'
  and trip.status in ('completed', 'infeasible', 'over_budget', 'degraded', 'failed');
~~~

The trip foreign keys cascade to itinerary items and logs. Anonymous accounts themselves are outside this cleanup.

The [SQL regression](../supabase/tests/guest_trips.sql) uses a rollback transaction to check ownership and the guest trip cap. Run it only on a disposable local Supabase database with migrations applied.
