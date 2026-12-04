# ULTRON cloud deployment

This is a deployment template, not a deployed service. It runs the API behind
Caddy-managed HTTPS and persists SQLite state in a Docker named volume.

## Suggested first server

For an initial single-owner pilot, start with a DigitalOcean Basic Droplet in
Singapore (SGP1), Ubuntu 24.04 LTS, 2 vCPU, 4 GiB RAM, and at least 80 GiB SSD.
The published Basic plan reference is about US$24/month before tax and optional
backups; confirm the live checkout price and bandwidth terms before creating it.
This is a starting point, not a capacity guarantee. Voice media is provided by
the external Live API and TURN relay; sustained multi-agent/container workloads
will need a larger host or separate worker nodes.

DigitalOcean lists Singapore (SGP1) as an available region:
https://docs.digitalocean.com/platform/regional-availability/
Current Droplet pricing:
https://www.digitalocean.com/pricing/droplets

## Provisioning checklist

1. Create an Ubuntu 24.04 server in Singapore. Do not create it until the owner
   has reviewed the price and approved billing.
2. Attach an SSH public key during creation. Do not use password SSH login.
3. Point a DNS A record for the chosen ULTRON hostname to the server public IPv4.
4. In the provider firewall, allow inbound TCP 22 only from the owner's
   trusted admin IP, and TCP 80/443 from the internet. Do not expose port 8000.
5. Install Docker Engine and the Compose plugin using the official Docker
   instructions for Ubuntu.
6. Clone the private repository using a narrowly scoped GitHub deploy key or
   another approved Git authentication method. Never put a GitHub token in a
   clone URL or shell history.
7. Copy deploy/cloud/.env.example to .env, fill values from a password manager or
   secret manager, then run chmod 600 .env. Generate separate secrets:
   - openssl rand -hex 32 for each HMAC secret.
   - Generate Fernet keys in a trusted Python environment with cryptography installed:
     python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   - Set a unique bootstrap owner password. Do not reuse an email or cloud password.
   - Add the OpenAI API key only if the owner wants model/voice features enabled.
8. Start from repository root with docker compose up -d --build.
9. Verify docker compose ps, docker compose logs --tail=100 api caddy,
   and curl -fsS https://YOUR_DOMAIN/health.
10. Log in once with the bootstrap username/password, then remove the bootstrap
    username/password variables from the runtime environment and recreate the API
    container. Bootstrap is only for the first owner; never expose the password.

## Security and operational boundaries

- Keep the real .env out of Git. It contains API keys and encryption keys.
- Back up the Docker volume and encryption keys separately; encrypted databases
  cannot be recovered if their keys are lost. Encrypt backups and test restore.
- The SQLite-backed API is a single-host pilot. Do not mount the same SQLite
  database into multiple API replicas. A production multi-node system needs a
  managed PostgreSQL migration, durable queue, migrations, monitoring and tested
  recovery procedures.
- The clean deployment does not register specialist adapters or start a worker
  supervisor. Agent execution remains disabled until reviewed deployment
  bootstrap code and isolated worker hosts are added.
- ULTRON_OPENAI_API_KEY enables configured text and Live voice providers at
  startup. Without it, those endpoints correctly return service unavailable.
  API key billing and model access are controlled by the provider account.
- Configure TURN separately using deploy/coturn/README.md. DNS, firewall,
  public relay reachability, and TURN credentials need operator verification.
- Do not expose the API port directly. Caddy is the only public HTTP entrypoint.
- Configure cloud snapshots/backups and OS security updates. Add MFA and
  recovery procedures before using this beyond a private pilot.
- No server, DNS record, cloud firewall, payment method, API key or phone has
  been provisioned by this repository change.
