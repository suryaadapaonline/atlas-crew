# Atlas Crew AI frontend

Next.js App Router, strict TypeScript, Tailwind CSS 4, Lucide, and Supabase SSR auth for Atlas Crew AI.

## Local development on Windows

Open two PowerShell terminals from the repository root.

**Terminal 1 — backend**

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

For authenticated saved trips, configure the backend with `REPOSITORY=supabase`, `SUPABASE_URL`, and `SUPABASE_ANON_KEY`. Keep `LLM_MODE=fake` for local planning. The API and OpenAPI are available at `http://127.0.0.1:8000` and `http://127.0.0.1:8000/docs`.

**Terminal 2 — frontend**

```powershell
cd frontend
Copy-Item .env.local.example .env.local
npm.cmd install
npm.cmd run dev
```

Edit `.env.local` with `NEXT_PUBLIC_SUPABASE_URL` and `NEXT_PUBLIC_SUPABASE_ANON_KEY` using only the public anon/publishable key. The frontend is available at `http://localhost:3000`. PowerShell uses `npm.cmd` here to avoid script-policy issues with `npm.ps1`.

Apply the repository migration first. In Supabase Auth URL settings, add `http://localhost:3000/login` and `http://localhost:3000/**` to the allowed redirect URLs and set the local site URL to `http://localhost:3000`. Create a test account at `/signup` or under **Authentication → Users**. Confirmation behavior follows the project's **Confirm email** setting.

Regenerate API types while the backend is running with `npm.cmd run api:types`. The checked-in `src/lib/api/generated.ts` is generated from the backend OpenAPI endpoint and must not be edited by hand.

Useful checks are `npm.cmd run lint`, `npm.cmd run typecheck`, `npm.cmd run format:check`, `npm.cmd run test`, `npm.cmd run build`, and `npm.cmd run test:e2e`. Build runs the Vitest suite, including the color contrast gate. Playwright saves 54 viewport/theme screenshots to `../docs/screenshots/` for landing, planner, live, finished, login, signup, empty/populated dashboard, and delete dialog at 360px, 768px, and 1280px. Visual auth uses a local signed-JWKS fixture and mocked planning API on port 3010. The real sign-in/create/reload/delete flow skips unless `E2E_REAL_AUTH=1`, `E2E_USER_EMAIL`, and `E2E_USER_PASSWORD` are set; configure real Supabase settings and start the backend with `REPOSITORY=supabase`, fake LLM mode, and CORS for `http://localhost:3010` first.

The default Playwright run checks signed-in rendering and guest redirects for `/trips`, `/trips/new`, and a saved trip in both `next dev` on port 3010 and `next build` followed by `next start` on port 3011. The protected-route test uses the local HTTP fixture so Next.js can still validate prerendering in development. It checks for the overlay, browser errors, and errors in the Next.js server output.

The planner guard also checks invalid and valid submissions against a local FastAPI memory repository with a signed mock session. A development-only check visits the form through localhost, 127.0.0.1, and the host's LAN IPv4 address when available.

`src/lib/api/sse.ts` uses fetch and ReadableStream to attach the current Supabase bearer token, refresh and retry once after 401, and stop retrying after a final 401 or any 403. The trip view passes an AbortSignal so unmounting closes the browser connection while the backend run continues. The `/dev/styleguide` route is unlinked and returns 404 in production.

The planner parses the budget decimal string into integer minor units before sending the request. All displayed trip totals come from the backend response or budget events. The dashboard formats backend minor-unit totals using the trip currency returned by the API.
