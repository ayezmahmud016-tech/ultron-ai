# Supabase-backed ULTRON API deployment

This config connects the existing FastAPI backend to the Supabase Auth user and the private `ultron` PostgreSQL schema. It does **not** deploy the service or create a cloud VM.

## Verified project mapping

The project is `wllqetfniynsqwvbvffj` in `ap-southeast-2`. The active owner row is:

- `owner_id`: `ultron-owner`
- `auth_subject`: `482b6651-1d9f-44ba-9638-302c4d677824`
- `status`: `active`

The database role `ultron_backend` currently exists as **NOLOGIN**, is not a superuser, and does not bypass RLS. That is a safe starting posture, but the API cannot connect until a deployment operator deliberately enables a password login for this dedicated role.

## 1. Create a dedicated database login

In Supabase SQL Editor, set a long, unique password for the existing least-privilege role. Replace the placeholder locally; never paste the password into ChatGPT or commit it:

```sql
ALTER ROLE ultron_backend LOGIN PASSWORD 'REPLACE_WITH_A_LONG_RANDOM_PASSWORD';
```

Do not grant this role superuser, `BYPASSRLS`, or access to unrelated schemas. The existing grants and RLS policies are already scoped to the private `ultron` schema.

## 2. Obtain a PostgreSQL connection string

In Supabase Dashboard → Project Settings → Database → Connection string, choose **Session pooler** (or direct connection if the deployment host supports the project's network path). Use the `ultron_backend` username and the password you set above. Keep TLS enabled. If the password contains URL-reserved characters, percent-encode it before placing it in the URL.

Do not use the Supabase `service_role` API key as a database password. Do not use the `postgres` database superuser for the ULTRON application.

## 3. Configure runtime environment

Copy the root `.env.example` to `.env`, replace every `CHANGE_ME` value, and set restrictive file permissions (for example, `chmod 600 .env` on Linux). Generate independent secrets for the approval signer and Fernet encryption keys. Keep all secrets in the host's secret manager where available.

The Supabase publishable key is intended for client use; it is not a database password. The backend uses it with the owner's bearer access token to validate the session against Supabase Auth. The service_role/secret API key is not required by this integration.

## 4. Start and verify

After a cloud host and DNS name are configured:

```bash
docker compose config
docker compose up -d --build
docker compose ps
docker compose logs --tail=100 api
```

Then verify:

- `GET /health` reports API liveness.
- `GET /v1/owner/me` with a valid Supabase access token returns `owner_id: ultron-owner`.
- Invalid, expired, or non-owner Supabase sessions receive `401`.
- The API can initialize PostgreSQL only when `ULTRON_DATABASE_URL`, the owner mapping, and the database login are all correct.

Never send an access token, refresh token, database URL, password, Fernet key, or signing secret in chat or logs.

## Current limitations

- No backend host, DNS, TLS certificate, or live container has been provisioned by this document.
- The owner mapping is active in Supabase, but `ultron_backend` remains NOLOGIN until the operator executes step 1.
- Supabase Auth verification currently calls the project's Auth user endpoint for each API request; this avoids storing the JWT signing secret but makes authentication dependent on Supabase Auth availability and adds a network round trip.
- The Compose stack includes Caddy and expects `ULTRON_DOMAIN` and `ULTRON_TLS_EMAIL`; it must not be exposed publicly before DNS, firewall, TLS, secrets, and host hardening are configured.
- The default deployment is single-owner. Multi-owner authorization and production session management require additional design and testing.
