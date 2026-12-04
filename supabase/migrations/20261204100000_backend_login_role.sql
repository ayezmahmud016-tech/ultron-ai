-- Dedicated non-login privilege group for the trusted ULTRON backend.
-- Create a separate LOGIN member with a secret supplied out-of-band at deployment.
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'ultron_backend') then
    create role ultron_backend nologin;
  end if;
end $$;
grant usage on schema ultron to ultron_backend;
grant select, insert, update, delete on all tables in schema ultron to ultron_backend;
grant usage, select on all sequences in schema ultron to ultron_backend;
alter default privileges in schema ultron grant select, insert, update, delete on tables to ultron_backend;
alter default privileges in schema ultron grant usage, select on sequences to ultron_backend;
do $$
declare r record;
begin
  for r in select tablename from pg_tables where schemaname = 'ultron' loop
    execute format('drop policy if exists backend_service_only on ultron.%I', r.tablename);
    execute format('create policy backend_service_only on ultron.%I for all to service_role, ultron_backend using (true) with check (true)', r.tablename);
  end loop;
end $$;