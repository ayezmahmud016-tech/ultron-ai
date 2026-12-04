-- ULTRON internal persistence schema. Not exposed through the Supabase Data API.
create schema if not exists ultron;
revoke all on schema ultron from public, anon, authenticated;
grant usage on schema ultron to service_role;

create table ultron.owners (
  owner_id text primary key,
  auth_subject uuid unique,
  display_name text,
  status text not null default 'active' check (status in ('active','suspended','disabled')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table ultron.agents (
  agent_id text primary key,
  owner_id text not null references ultron.owners(owner_id) on delete cascade,
  display_name text not null,
  role text not null,
  workspace_id text not null unique,
  capabilities jsonb not null default '[]'::jsonb check (jsonb_typeof(capabilities) = 'array'),
  enabled boolean not null default false,
  adapter_key text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (owner_id, agent_id)
);

create table ultron.workspaces (
  workspace_id text primary key,
  owner_id text not null references ultron.owners(owner_id) on delete cascade,
  agent_id text not null,
  label text not null,
  status text not null default 'active' check (status in ('active','disabled','archived')),
  created_at timestamptz not null default now(),
  unique (owner_id, workspace_id),
  foreign key (owner_id, agent_id) references ultron.agents(owner_id, agent_id) deferrable initially deferred
);

create table ultron.tasks (
  task_id text primary key,
  owner_id text not null references ultron.owners(owner_id) on delete cascade,
  owner_request_id text not null,
  agent_id text not null,
  workspace_id text not null,
  capability text not null,
  action text not null check (action in ('read','write','send','publish','delete','purchase','account_change','payment')),
  status text not null check (status in ('planned','awaiting_approval','running','completed','failed','cancelled')),
  input_data jsonb not null default '{}'::jsonb,
  approval_id text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  foreign key (owner_id, agent_id) references ultron.agents(owner_id, agent_id),
  foreign key (owner_id, workspace_id) references ultron.workspaces(owner_id, workspace_id)
);
create index tasks_owner_status_created_idx on ultron.tasks(owner_id, status, created_at desc);
create index tasks_agent_status_idx on ultron.tasks(owner_id, agent_id, status);

create table ultron.approvals (
  approval_id text primary key,
  owner_id text not null references ultron.owners(owner_id) on delete cascade,
  task_id text not null unique references ultron.tasks(task_id) on delete cascade,
  approved boolean not null,
  approved_by text not null,
  decision_reason text,
  created_at timestamptz not null default now()
);

create table ultron.workspace_grants (
  grant_id text primary key,
  owner_id text not null references ultron.owners(owner_id) on delete cascade,
  source_agent_id text not null,
  target_workspace_id text not null,
  operations jsonb not null check (jsonb_typeof(operations) = 'array' and jsonb_array_length(operations) > 0),
  expires_at timestamptz,
  revoked_at timestamptz,
  created_at timestamptz not null default now(),
  foreign key (owner_id, source_agent_id) references ultron.agents(owner_id, agent_id),
  foreign key (owner_id, target_workspace_id) references ultron.workspaces(owner_id, workspace_id)
);

create table ultron.task_results (
  task_id text primary key references ultron.tasks(task_id) on delete cascade,
  owner_id text not null references ultron.owners(owner_id) on delete cascade,
  agent_id text not null,
  success boolean not null,
  output_data jsonb not null default '{}'::jsonb,
  error_summary text,
  created_at timestamptz not null default now(),
  foreign key (owner_id, agent_id) references ultron.agents(owner_id, agent_id)
);

create table ultron.task_leases (
  task_id text primary key references ultron.tasks(task_id) on delete cascade,
  owner_id text not null references ultron.owners(owner_id) on delete cascade,
  worker_id text not null,
  acquired_at timestamptz not null default now(),
  expires_at timestamptz not null check (expires_at > acquired_at)
);

create table ultron.approval_nonces (
  nonce_hash text primary key,
  owner_id text not null references ultron.owners(owner_id) on delete cascade,
  task_id text not null references ultron.tasks(task_id) on delete cascade,
  consumed_at timestamptz not null default now()
);

create table ultron.credential_metadata (
  credential_id text primary key,
  owner_id text not null references ultron.owners(owner_id) on delete cascade,
  name text not null,
  provider text,
  status text not null default 'active' check (status in ('active','revoked')),
  created_at timestamptz not null default now(),
  revoked_at timestamptz
);
create table ultron.credential_grants (
  grant_id text primary key,
  owner_id text not null references ultron.owners(owner_id) on delete cascade,
  credential_id text not null references ultron.credential_metadata(credential_id) on delete cascade,
  agent_id text not null,
  purpose text not null,
  expires_at timestamptz,
  revoked_at timestamptz,
  created_at timestamptz not null default now(),
  foreign key (owner_id, agent_id) references ultron.agents(owner_id, agent_id)
);

create table ultron.memory_records (
  memory_id text primary key,
  owner_id text not null references ultron.owners(owner_id) on delete cascade,
  agent_id text,
  workspace_id text,
  memory_type text not null check (memory_type in ('owner_preference','conversation_summary','task_fact','agent_note')),
  content_ciphertext bytea not null,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  foreign key (owner_id, agent_id) references ultron.agents(owner_id, agent_id),
  foreign key (owner_id, workspace_id) references ultron.workspaces(owner_id, workspace_id),
  check ((agent_id is null and workspace_id is null) or (agent_id is not null and workspace_id is not null))
);
create index memory_owner_type_idx on ultron.memory_records(owner_id, memory_type, updated_at desc);

create table ultron.audit_events (
  event_id bigint generated always as identity primary key,
  owner_id text not null references ultron.owners(owner_id) on delete cascade,
  actor_type text not null check (actor_type in ('owner','supreme_agent','agent','system')),
  actor_id text,
  event_type text not null,
  resource_type text,
  resource_id text,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);
create index audit_owner_created_idx on ultron.audit_events(owner_id, created_at desc);
create index audit_resource_idx on ultron.audit_events(owner_id, resource_type, resource_id);

-- Defense in depth: no client-role access. Only trusted backend service_role may use this schema.
revoke all on all tables in schema ultron from public, anon, authenticated;
grant select, insert, update, delete on all tables in schema ultron to service_role;
grant usage, select on all sequences in schema ultron to service_role;
alter default privileges in schema ultron revoke all on tables from public, anon, authenticated;
alter default privileges in schema ultron grant select, insert, update, delete on tables to service_role;
alter default privileges in schema ultron revoke all on sequences from public, anon, authenticated;
alter default privileges in schema ultron grant usage, select on sequences to service_role;

do $$
declare r record;
begin
  for r in select tablename from pg_tables where schemaname = 'ultron' loop
    execute format('alter table ultron.%I enable row level security', r.tablename);
  end loop;
end $$;

-- The function is an event-trigger callback, not an application RPC endpoint.
revoke all on function public.rls_auto_enable() from public, anon, authenticated;
