-- Run only against a disposable local Supabase database with migrations applied.
begin;

insert into auth.users (id, aud, role, is_anonymous)
values
    ('b0000000-0000-4000-8000-000000000001', 'authenticated', 'authenticated', false),
    ('b0000000-0000-4000-8000-000000000002', 'authenticated', 'authenticated', true);

insert into public.trips (user_id, origin, destination, start_date, end_date, travelers, budget_minor, currency)
values ('b0000000-0000-4000-8000-000000000001', 'Bengaluru', 'Goa',
        current_date + 1, current_date + 2, 1, 100000, 'INR');

set local role authenticated;
set local request.jwt.claims = '{"sub":"b0000000-0000-4000-8000-000000000002","role":"authenticated","is_anonymous":true}';

do $$
begin
    if exists (select 1 from public.trips) then
        raise exception 'Guest can read a different user''s trip';
    end if;

    insert into public.trips (user_id, origin, destination, start_date, end_date, travelers, budget_minor, currency)
    select (select auth.uid()), 'Bengaluru', 'Goa', current_date + 1, current_date + 2, 1, 100000, 'INR'
    from generate_series(1, 5);

    begin
        insert into public.trips (user_id, origin, destination, start_date, end_date, travelers, budget_minor, currency)
        values ((select auth.uid()), 'Bengaluru', 'Goa', current_date + 1, current_date + 2, 1, 100000, 'INR');
        raise exception 'Guest was allowed to exceed the trip cap';
    exception when sqlstate 'PT429' then
        null;
    end;

    delete from public.trips where id = (select id from public.trips limit 1);
    insert into public.trips (user_id, origin, destination, start_date, end_date, travelers, budget_minor, currency)
    values ((select auth.uid()), 'Bengaluru', 'Goa', current_date + 1, current_date + 2, 1, 100000, 'INR');

    if (select count(*) from public.trips) <> 5 then
        raise exception 'Guest could not replace a deleted trip';
    end if;
end;
$$;

rollback;
