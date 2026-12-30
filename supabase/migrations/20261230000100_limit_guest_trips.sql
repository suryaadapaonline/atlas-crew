-- Applies to authenticated guest inserts through both FastAPI and PostgREST.
create or replace function public.enforce_guest_trip_limit()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
begin
    if (select auth.jwt() -> 'is_anonymous') = 'true'::jsonb
       and new.user_id = (select auth.uid()) then
        perform pg_catalog.pg_advisory_xact_lock(
            pg_catalog.hashtextextended('atlas_guest_trip_limit:' || new.user_id::text, 0)
        );
        if (select count(*) from public.trips where user_id = new.user_id) >= 5 then
            raise sqlstate 'PT429' using message = 'Guest trip limit reached.';
        end if;
    end if;
    return new;
end;
$$;

revoke execute on function public.enforce_guest_trip_limit() from public, anon;

drop trigger if exists enforce_guest_trip_limit on public.trips;
create trigger enforce_guest_trip_limit
    before insert on public.trips
    for each row execute function public.enforce_guest_trip_limit();
