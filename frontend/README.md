# Atlas Crew AI frontend

Next.js App Router, strict TypeScript, Tailwind CSS 4, and Lucide interface for Milestone 5 Rounds 1 and 2.

## Local development on Windows

Open two PowerShell terminals from the repository root.

**Terminal 1 — backend**

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The API and OpenAPI are available at `http://127.0.0.1:8000` and `http://127.0.0.1:8000/docs`.

**Terminal 2 — frontend**

```powershell
cd frontend
Copy-Item .env.local.example .env.local
npm.cmd install
npm.cmd run dev
```

The frontend is available at `http://localhost:3000`. PowerShell uses `npm.cmd` here to avoid script-policy issues with `npm.ps1`.

Regenerate API types while the backend is running with `npm.cmd run api:types`. The checked-in `src/lib/api/generated.ts` is generated from the backend OpenAPI endpoint and must not be edited by hand.

Useful checks are `npm.cmd run lint`, `npm.cmd run typecheck`, `npm.cmd run test`, `npm.cmd run build`, and `npm.cmd run test:e2e`. Build runs the Vitest suite, including the color contrast gate. The Playwright smoke test installs/runs Chromium and writes 24 viewport/theme screenshots to `../docs/screenshots/`.

`src/lib/api/sse.ts` uses fetch and ReadableStream so an access token can be sent in a future milestone. The trip view passes an AbortSignal so unmounting closes the browser connection while the backend run continues. The `/dev/styleguide` route is unlinked and returns 404 in production.

The planner parses the budget decimal string into integer minor units before sending the request. All displayed trip totals come from the backend response or budget events. No screenshots were generated for this round.
