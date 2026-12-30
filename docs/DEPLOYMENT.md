# Deploy Atlas Crew AI

Deploy the FastAPI backend on Render, the Next.js frontend on Vercel, and use Supabase for Auth and saved trips. The deployment starts with FakeLLM and mock travel providers.

## 1. Clear the secret scan finding before pushing

Gitleaks 8.30.1 scanned all 34 commits reachable from the local refs and reflogs, the staged diff, and the working tree, including ignored files. The scan used its standard rules plus checks for Supabase key prefixes and nonempty provider credential assignments.

| Location | Finding | Action before publishing |
| --- | --- | --- |
| `.env.example:10` in `6f718bc826e6` and `825c8a159b29` | The same nonempty value assigned to `GEMINI_API_KEY` in both commits. It matches the ignored local `.env` assignment. The value's validity was not tested. | Treat it as exposed. If issued by Google, revoke it in Google AI Studio or Google Cloud. Replace it locally only if you still use Gemini. Clean the history before pushing. |
| `frontend/.env.local.example:3` in `b799d2683c79` | Public Supabase publishable key. The current example has a blank placeholder. | Confirm RLS and use a blank placeholder for any public example. Supabase intentionally exposes this key to browsers. |
| Ignored `.env`, `frontend/.env.local`, dependencies and Next.js build files | Local credential configuration, copies of the publishable key, and scanner matches in installed packages and generated files. No matches in the staged diff. | Keep these paths out of commits and upload artifacts. |

The scan reports patterns and local history. Verify any other clones or remote branches separately if you have already pushed. Use a fresh local clone for a history rewrite and keep your uncommitted work backed up privately. Follow GitHub's instructions for `git filter-repo --sensitive-data-removal --replace-text`, or remove the affected example file from rewritten history and recreate it with blank values. Keep any replacement file outside the repo. Rerun the scan before publishing the cleaned history. If the affected commits already reached a shared remote, coordinate the rewrite with collaborators first. [GitHub sensitive data removal guide](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository)

## 2. Publish the cleaned branch to GitHub

1. On GitHub, select **+**, then **New repository**. Pick a name and choose **Private** until you review what will be public. If pushing an existing local repo, leave the README, license and ignore-template options unchecked.
2. Click **Create repository** and copy the HTTPS URL from the new repository's **Quick setup** section.
3. From the cleaned local repo, run `git status --short`. Stage the intended files by name, review the staged file list with `git diff --cached --name-only`, then commit. Local environment files, caches and keys should be absent from that list.
4. Run `git remote`. If there is no `origin`, run `git remote add origin URL_FROM_GITHUB` with the copied URL. If `origin` exists, verify in your Git client that it points to the repo you intend to use. Run `git push -u origin HEAD` and complete GitHub's sign-in prompt.
5. On GitHub, open the pushed branch and verify it contains `render.yaml`, `backend/Dockerfile`, `frontend/package-lock.json`, and both SQL migrations. [GitHub import instructions](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github)

## 3. Prepare Supabase

1. Open your Supabase project. In **Connect** or **Settings → API Keys**, locate the Project URL and the **Publishable** key. The legacy **anon** public key also works. Use the same project for Render and Vercel. [Supabase API keys](https://supabase.com/docs/guides/getting-started/api-keys)
2. In **SQL Editor**, apply the files in [supabase/migrations](../supabase/migrations/) in filename order if they are pending. Check **Table Editor** to confirm RLS is enabled on `trips`, `itinerary_items`, and `agent_logs`. Review the policies and guest trip cap. [Repository migration guide](supabase.md)
3. In **Authentication**, open **Sign In / Providers** and enable **Anonymous Sign-Ins**. Confirm the project's JWT signing mode before deploying. The Blueprint uses JWKS for asymmetric signing. [Supabase anonymous sign-in](https://supabase.com/docs/guides/auth/auth-anonymous)
4. In Cloudflare's **Turnstile** dashboard, create a widget. Add the Vercel production hostname once you know it. In Supabase Auth settings, open **Bot and Abuse Protection**, enable CAPTCHA, choose Turnstile, and enter its private secret there. Put the public site key in Vercel. [Supabase CAPTCHA setup](https://supabase.com/docs/guides/auth/auth-captcha)

## 4. Deploy the backend on Render

1. Sign in to Render. Select **New → Blueprint** and connect the cleaned GitHub repository and branch. Render reads `render.yaml` at the repo root.
2. Review the service named `atlas-crew-api`. The Blueprint uses the **Docker** runtime, the `backend` root, the **0.5 CPU / 512 MB** paid plan, one instance and the `/health` probe. Review pricing before applying. Leave autoscaling off.
3. Supply the Project URL and public key from Supabase in Render's environment prompts. Enter `[]` for `API_CORS_ORIGINS` while the frontend URL is unknown. The remaining default variables come from the Blueprint. Click **Deploy Blueprint**.
4. When the service is live, copy the HTTPS service origin from its page. Open that origin followed by `/health`. It should report `ok`, `production`, `fake`, and `mock`. This endpoint checks process readiness. The authenticated smoke test checks database access.
5. In the service settings, verify the instance count is **1** and use manual deploys. Apply release updates during a quiet period. [Render Blueprints](https://render.com/docs/infrastructure-as-code)

Run one backend instance and one Uvicorn worker. The running planner tasks, live SSE event buffers, request rate limits and concurrent-run cap live in one process. Supabase persists completed plans and logs. Deploys, restarts and idle stops can interrupt active runs and reset process-local state. An overlapping rollout can briefly split requests across the old and new processes.

Render documents up to 100 minutes for HTTP responses. The **Free** plan spins down after 15 minutes without inbound traffic. The next request can take about a minute, and local files disappear on spin-down or restart. Use Free only if that interruption is acceptable. If you ever enable Gemini, see the persistent-volume and quota requirements in [DEMO_MODE.md](DEMO_MODE.md). [Render long-running requests](https://render.com/docs/render-vs-vercel-comparison), [Render Free limitations](https://render.com/docs/free)

## 5. Deploy the frontend on Vercel

1. In Vercel, select **Add New → Project**. Import the same GitHub repository and select the branch you intend to publish as Production.
2. Under **Configure Project**, set **Framework Preset** to **Next.js**. Click **Edit** next to **Root Directory** and choose `frontend`. Keep the default framework output directory. Use Node.js **22.x**, matching CI, and the npm lockfile. Set the Build Command to `npm run build` if you want the repository's test and typecheck gates in every build.
3. In **Environment Variables**, add these variables for **Production** using the sources in the table below.
   - `NEXT_PUBLIC_API_BASE_URL`
   - `NEXT_PUBLIC_SUPABASE_URL`
   - `NEXT_PUBLIC_SUPABASE_ANON_KEY`
   - `NEXT_PUBLIC_TURNSTILE_SITE_KEY`
   - `NEXT_PUBLIC_ENABLE_GEMINI` (optional)
4. Click **Deploy** and copy the stable production origin from **Settings → Domains**. When you change a `NEXT_PUBLIC_` variable, redeploy to rebuild it into the client. [Vercel monorepo setup](https://vercel.com/docs/monorepos), [Next.js environment variables](https://nextjs.org/docs/app/guides/environment-variables)

### Environment variable sources

| Where | Variable | Source and purpose |
| --- | --- | --- |
| Render Blueprint | `ENV`, `LLM_MODE`, `GEMINI_DISABLED`, `PROVIDER_MODE`, `REPOSITORY` | `render.yaml` supplies the production, fake LLM, mock provider and Supabase repository settings. |
| Render | `PORT` | The hosting platform injects the HTTP port. The container uses its local default when this is absent. |
| Render | `SUPABASE_URL` | Project URL from Supabase **Connect**. Use the project origin. |
| Render | `SUPABASE_ANON_KEY` | Public publishable key from the same project, or the legacy public anon key. |
| Render Blueprint | `SUPABASE_JWT_MODE` | The Blueprint uses JWKS. A legacy HS256 project requires an explicit mode change and `SUPABASE_JWT_SECRET` from Supabase JWT settings, supplied only to the backend. |
| Render | `API_CORS_ORIGINS` | JSON list of exact frontend origins from Vercel **Domains**. |
| Render, optional | `API_RATE_LIMIT_PER_MINUTE` | Choose the per-user creation limit. Set it temporarily for the smoke test and restore the app default afterward. |
| Render, optional | `API_TRUSTED_PROXY_COUNT` | Trusted forwarding hops verified for your ingress. The default ignores forwarding headers and may share IP buckets across callers behind a proxy. |
| Vercel | `NEXT_PUBLIC_API_BASE_URL` | The HTTPS origin on your Render service page. |
| Vercel | `NEXT_PUBLIC_SUPABASE_URL` | Same Supabase Project URL as the backend. |
| Vercel | `NEXT_PUBLIC_SUPABASE_ANON_KEY` | Same public key used on the backend. |
| Vercel | `NEXT_PUBLIC_TURNSTILE_SITE_KEY` | Public site key of the Turnstile widget with the production hostname allowed. |
| Vercel, optional | `NEXT_PUBLIC_ENABLE_GEMINI` | Frontend opt-in control. Omit it for demo-only deployment. |

## 6. Connect the frontend origin

1. In Supabase, open **Authentication → URL Configuration**. Set **Site URL** to the stable Vercel origin. In **Redirect URLs**, add its `/login` URL and the default signup redirect `/login?next=%2Ftrips%2Fnew` on that same origin. Add other exact redirect targets only if you use them. Keep localhost entries if you still develop against this project. [Supabase redirect URLs](https://supabase.com/docs/guides/auth/redirect-urls)
2. In Render, open **atlas-crew-api → Environment**. Edit `API_CORS_ORIGINS` to a JSON list of the exact frontend origins. For example, the form is `["https://YOUR-FRONTEND.vercel.app"]`. Omit trailing slashes and paths. Save and deploy the changes.
3. In Turnstile, verify the production hostname is allowed and that Supabase and Vercel use credentials from the same widget. Redeploy Vercel if you changed the public site key.

## 7. Run the production smoke test

Run this before sharing the site, preferably against a disposable deployment and Supabase project. The smoke test uses one new guest account, one FakeLLM run and one rate-limit probe. It deletes the test trips and verifies the guest trip list is empty. The Supabase Auth account remains and can be removed in **Authentication → Users**.

1. In Render **Environment**, set `API_RATE_LIMIT_PER_MINUTE` to `1`. Save and deploy. Wait for health to recover and avoid other traffic from the same client during the test.
2. Install the repo's frontend dependencies and the Chromium browser with `npm ci` and `npx playwright install chromium` from `frontend`.
3. From the repo root, replace the two placeholder origins and run:

   ```powershell
   node scripts/prod_smoke.mjs --api https://YOUR-BACKEND.onrender.com --web https://YOUR-FRONTEND.vercel.app
   ```

4. In the Chromium window, click **Try the demo**. Complete Turnstile and click **Try the demo** again if prompted. The script checks the guest session, the trip SSE stream through `done`, the saved mock plan, `429` with `Retry-After`, and cleanup. It checks CORS, a signed-out `401`, and headers on both origins before opening the browser. If trip cleanup reports a failure, use the guest dashboard in the open Chromium window to remove the test trips.
5. Remove the temporary `API_RATE_LIMIT_PER_MINUTE` override or restore your intended limit, then redeploy Render even if the smoke test failed. Only after the checks pass, share the Vercel production URL.

## Local container check

From the repo root:

```powershell
docker build -t atlas-crew-api:local backend
docker run --rm --name atlas-local -p 127.0.0.1:8000:8000 -e ENV=production -e REPOSITORY=memory atlas-crew-api:local
```

In a second terminal, run `Invoke-RestMethod http://127.0.0.1:8000/health` and `docker inspect --format '{{.State.Health.Status}}' atlas-local`. When finished, use Ctrl+C in the container terminal. The backend build context copies the runtime package and packaging metadata. All deployment credentials are configured at runtime.

## Cloud Run alternative

1. Build the same `backend` image for Linux/amd64 and publish that image to Artifact Registry. In **Cloud Run → Deploy container**, select the image and give the service unauthenticated ingress for the browser. Atlas Crew still verifies Supabase JWTs on trip endpoints. [Cloud Run container contract](https://docs.cloud.google.com/run/docs/container-contract)
2. Set service-level **minimum and maximum instances to 1**, use one active revision with all traffic, and choose **instance-based billing** so the graph can run after the POST response. Configure the same backend env vars using runtime settings or Secret Manager for sensitive values. Configure an HTTP probe on `/health`. Use the Cloud Run origin in Vercel. [Scaling limits](https://docs.cloud.google.com/run/docs/configuring/max-instances), [Billing and background processing](https://docs.cloud.google.com/run/docs/configuring/billing-settings)
3. Set a request timeout that covers the SSE connection. Cloud Run defaults to five minutes and allows up to 60 minutes. Heartbeats do not extend the request deadline. A zero minimum allows scale-to-zero and cold starts. Even a warm instance can be replaced, and Cloud Run can temporarily exceed the maximum during maintenance or rollouts. Use Render for this single-process demo if uninterrupted routing matters. Keep Gemini off on ephemeral storage. [Cloud Run request timeout](https://docs.cloud.google.com/run/docs/configuring/request-timeout)
