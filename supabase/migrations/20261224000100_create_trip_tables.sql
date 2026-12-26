create table if not exists public.trips (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users(id) on delete cascade,
    title text,
    origin text not null,
    destination text not null,
    start_date date not null,
    end_date date not null,
    travelers integer not null,
    budget_minor bigint not null,
    currency text not null,
    preferences jsonb not null default '{}'::jsonb,
    status text not null default 'queued',
    total_cost_minor bigint,
    revision_count integer not null default 0,
    final_plan jsonb,
    idempotency_key text,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    constraint trips_dates_order check (end_date > start_date),
    constraint trips_travelers_range check (travelers between 1 and 12),
    constraint trips_budget_positive check (budget_minor > 0),
    constraint trips_status_valid check (status in (
        'queued', 'running', 'completed', 'infeasible', 'over_budget', 'degraded', 'failed'
    )),
    constraint trips_revision_nonnegative check (revision_count >= 0)
);
create unique index if not exists trips_user_idempotency_unique
    on public.trips (user_id, idempotency_key) where idempotency_key is not null;
create index if not exists trips_user_created_idx on public.trips (user_id, created_at desc);

create table if not exists public.itinerary_items (
    id uuid primary key default gen_random_uuid(),
    trip_id uuid not null references public.trips(id) on delete cascade,
    user_id uuid not null references auth.users(id) on delete cascade,
    day_index integer not null,
    position integer not null,
    kind text not null check (kind in ('flight', 'stay', 'activity', 'meal', 'transit')),
    title text not null,
    details jsonb not null default '{}'::jsonb,
    local_date date,
    start_time time,
    end_time time,
    cost_minor bigint not null default 0 check (cost_minor >= 0),
    provider text,
    external_ref text,
    check (day_index >= 0),
    check (position >= 0)
);
create index if not exists itinerary_trip_day_position_idx
    on public.itinerary_items (trip_id, day_index, position);

create table if not exists public.agent_logs (
    id uuid primary key default gen_random_uuid(),
    trip_id uuid not null references public.trips(id) on delete cascade,
    user_id uuid not null references auth.users(id) on delete cascade,
    seq bigint not null,
    agent text not null,
    event_type text not null,
    revision_no integer not null default 0,
    payload jsonb not null default '{}'::jsonb,
    tokens_in integer,
    tokens_out integer,
    latency_ms integer,
    created_at timestamptz not null default now(),
    constraint agent_logs_trip_seq_unique unique (trip_id, seq),
    check (seq > 0),
    check (revision_no >= 0)
);
create index if not exists agent_logs_trip_seq_idx on public.agent_logs (trip_id, seq);

create or replace function public.set_updated_at()
returns trigger language plpgsql set search_path = '' as $$
begin
    new.updated_at = now();
    return new;
end;
$$;
drop trigger if exists trips_set_updated_at on public.trips;
create trigger trips_set_updated_at before update on public.trips
for each row execute function public.set_updated_at();

alter table public.trips enable row level security;
alter table public.itinerary_items enable row level security;
alter table public.agent_logs enable row level security;
revoke all on table public.trips, public.itinerary_items, public.agent_logs from anon, authenticated;
grant select, insert, update, delete on table public.trips to authenticated;
grant select, insert, update, delete on table public.itinerary_items to authenticated;
grant select, insert on table public.agent_logs to authenticated;

drop policy if exists trips_select_own on public.trips;
create policy trips_select_own on public.trips for select to authenticated
using ((select auth.uid()) = user_id);
drop policy if exists trips_insert_own on public.trips;
create policy trips_insert_own on public.trips for insert to authenticated
with check ((select auth.uid()) = user_id);
drop policy if exists trips_update_own on public.trips;
create policy trips_update_own on public.trips for update to authenticated
using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
drop policy if exists trips_delete_own on public.trips;
create policy trips_delete_own on public.trips for delete to authenticated
using ((select auth.uid()) = user_id);

drop policy if exists itinerary_select_own on public.itinerary_items;
create policy itinerary_select_own on public.itinerary_items for select to authenticated
using ((select auth.uid()) = user_id and exists (
    select 1 from public.trips t where t.id = trip_id and t.user_id = (select auth.uid())
));
drop policy if exists itinerary_insert_own on public.itinerary_items;
create policy itinerary_insert_own on public.itinerary_items for insert to authenticated
with check ((select auth.uid()) = user_id and exists (
    select 1 from public.trips t where t.id = trip_id and t.user_id = (select auth.uid())
));
drop policy if exists itinerary_update_own on public.itinerary_items;
create policy itinerary_update_own on public.itinerary_items for update to authenticated
using ((select auth.uid()) = user_id and exists (
    select 1 from public.trips t where t.id = trip_id and t.user_id = (select auth.uid())
)) with check ((select auth.uid()) = user_id and exists (
    select 1 from public.trips t where t.id = trip_id and t.user_id = (select auth.uid())
));
drop policy if exists itinerary_delete_own on public.itinerary_items;
create policy itinerary_delete_own on public.itinerary_items for delete to authenticated
using ((select auth.uid()) = user_id and exists (
    select 1 from public.trips t where t.id = trip_id and t.user_id = (select auth.uid())
));

drop policy if exists agent_logs_select_own on public.agent_logs;
create policy agent_logs_select_own on public.agent_logs for select to authenticated
using ((select auth.uid()) = user_id and exists (
    select 1 from public.trips t where t.id = trip_id and t.user_id = (select auth.uid())
));
drop policy if exists agent_logs_insert_own on public.agent_logs;
create policy agent_logs_insert_own on public.agent_logs for insert to authenticated
with check ((select auth.uid()) = user_id and exists (
    select 1 from public.trips t where t.id = trip_id and t.user_id = (select auth.uid())
));
