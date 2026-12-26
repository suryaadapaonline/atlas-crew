# Supabase setup

This repository contains migrations only; applying them is an operator action. The backend never uses a service-role credential.

## Configure the backend

Set these values in the backend process environment or its private `.env` file:

```dotenv
SUPABASE_URL=https://<project-ref>.supabase.co
SUPABASE_ANON_KEY=<publishable-or-legacy-anon-key>
REPOSITORY=supabase
SUPABASE_JWT_MODE=jwks
SUPABASE_JWT_AUD=authenticated
```

JWKS mode derives `https://<project-ref>.supabase.co/auth/v1/.well-known/jwks.json` from `SUPABASE_URL`. For a project still using legacy HS256 signing, set `SUPABASE_JWT_MODE=hs256` and configure `SUPABASE_JWT_SECRET` privately from the Auth signing-key settings. Do not put credentials in this document, `.env.example`, source control, or logs. The default `REPOSITORY=memory` keeps local tests and development independent from Supabase.

## Apply the migrations

Apply the SQL files in filename order. The current migration is:

1. `supabase/migrations/20261224000100_create_trip_tables.sql`

To use the Supabase Dashboard, open **SQL Editor**, paste the complete migration file, and run it once against the intended project. To use the Supabase CLI, link the local project and push the migrations:

```powershell
cd C:\path\to\AtlasCrew
supabase login
supabase link --project-ref <project-ref>
supabase db push
```

The migration uses `IF NOT EXISTS` for tables and indexes and replaces its trigger and named policies, so rerunning it is safe for the objects it owns. Review the SQL editor result or CLI output for errors before starting the backend with `REPOSITORY=supabase`.

## Policies and checks

- `trips`: authenticated users can select, insert, update, and delete rows where `user_id = auth.uid()`.
- `itinerary_items`: the same owner operations apply, and each operation checks that `trip_id` belongs to that same user.
- `agent_logs`: owners can select and insert logs for their own trips. There are no update or delete policies or table grants.
- The `anon` role has no table grants and there are no policies for it.

After applying, check that all three tables have RLS enabled; the policies target `authenticated`; the item/log policies contain the trip ownership check; only authenticated has the listed grants; and the `trips_user_created_idx`, `itinerary_trip_day_position_idx`, `agent_logs_trip_seq_idx`, and partial idempotency index exist. Confirm the `trips_set_updated_at` trigger is attached to `public.trips`.

Run the optional account-level check after creating two disposable Supabase Auth accounts:

```powershell
$env:SUPABASE_URL = 'https://<project-ref>.supabase.co'
$env:SUPABASE_ANON_KEY = '<anon-key>'
$env:TEST_USER_A_EMAIL = '<user-a-email>'
$env:TEST_USER_A_PASSWORD = '<user-a-password>'
$env:TEST_USER_B_EMAIL = '<user-b-email>'
$env:TEST_USER_B_PASSWORD = '<user-b-password>'
python scripts/verify_rls.py
```

The script signs in both accounts using the anon key, performs the checks listed in its output, and prints PASS/FAIL results without printing tokens or keys. It creates and deletes temporary test rows. Do not use real trip data or important accounts.
