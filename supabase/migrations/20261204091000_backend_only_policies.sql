-- Explicit backend-only policies document the intended service boundary.
do $$
declare r record;
begin
  for r in select tablename from pg_tables where schemaname = 'ultron' loop
    execute format('create policy backend_service_only on ultron.%I for all to service_role using (true) with check (true)', r.tablename);
  end loop;
end $$;
