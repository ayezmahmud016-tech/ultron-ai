# ULTRON cloud deployment — Google Cloud

This is a deployment template, not a deployed service. It runs the API behind
Caddy-managed HTTPS and persists SQLite state in a Docker named volume.

## Selected provider: Google Cloud

The initial target is Compute Engine's Always Free `e2-micro` allowance:

- Machine: `e2-micro` (shared-core, 1 GiB memory).
- Region must be one of `us-west1` (Oregon), `us-central1` (Iowa), or
  `us-east1` (South Carolina) to qualify for the VM allowance.
- Standard persistent disk: up to 30 GB-months.
- North America outbound transfer allowance: 1 GiB/month.
- One non-preemptible `e2-micro` VM's monthly hours are covered, subject to
  the published Free Tier rules.

Official limits:
https://docs.cloud.google.com/free/docs/free-cloud-features

**Important cost warning:** Google Cloud requires an active billing account for
Free Tier use. Usage beyond Free Tier limits is billed on a paid billing account.
The $300 new-customer trial credit lasts 90 days; it is not permanent. The
published external IPv4 allowance is only one hour per month, so a continuously
running public IPv4 address can add charges (currently listed at US$0.005/hour
for an in-use standard-VM address). Internet egress beyond the allowance,
domains, backups, logs, and any non-free resources can also cost money. Review
the live pricing and configure billing alerts before creating resources. Budget
alerts notify; they do not automatically cap spending.

External IP pricing:
https://cloud.google.com/vpc/network-pricing

## Capacity and suitability

An `e2-micro` is only a lightweight pilot host. It has 1 GiB memory and shared
CPU. Running Docker image builds, API, Caddy, voice relay, databases, and
multiple agent containers together is not a realistic target. Build images in
GitHub Actions or another build environment, then pull the finished image onto
the VM. Start with the API and reverse proxy only. Do not run Docker agent
workloads, TURN relay, or heavy background workers on this VM. Expect to resize
to a paid machine before a reliable always-on, multi-agent production rollout.

The Always Free VM regions are in the United States, not Asia. For lower
latency from Bangladesh, an Asian region such as Singapore may be preferable
but does not qualify for the e2-micro Always Free VM allowance.

## Provisioning checklist

1. Create or select a Google Cloud project and complete the owner's billing
   verification. Do not enable a paid billing account or create billable
   resources until the owner has reviewed the billing terms.
2. In the Google Cloud Console, enable the Compute Engine API.
3. Create one VM using:
   - Region: `us-central1` (Iowa) for the Free Tier target; `us-west1` and
     `us-east1` are also eligible.
   - Machine family/type: E2 / `e2-micro`.
   - Boot disk: Ubuntu 24.04 LTS, Standard persistent disk, no more than 30 GB.
   - Do not add GPUs, premium images, extra disks, load balancers, Cloud NAT,
     or other optional paid services.
4. Configure the VPC firewall to allow TCP 80/443 from the internet and TCP 22
   only from the owner's trusted admin IP. Do not expose port 8000. Prefer
   OS Login or SSH keys; disable password SSH login.
5. Review the external IPv4 charge before assigning a public address. A stable
   public IPv4 address is useful for DNS but is not covered for a full month by
   the published free allowance. An ephemeral IPv4 address can change when the
   VM is stopped. IPv6-only access may not work from every client network.
6. Point a DNS A record for the chosen ULTRON hostname to the VM's public IPv4
   address (or configure IPv6 deliberately and verify client reachability).
7. Install Docker Engine and the Compose plugin using the official Docker
   instructions for Ubuntu. On this small VM, avoid building the API image on
   the host; build it in CI and pull it from a registry.
8. Clone the private repository using a narrowly scoped GitHub deploy key or
   another approved Git authentication method. Never put a GitHub token in a
   clone URL or shell history.
9. Copy `deploy/cloud/.env.example` to `.env`, fill values from a password
   manager or secret manager, then run `chmod 600 .env`. Generate separate
   secrets:
   - `openssl rand -hex 32` for each HMAC secret.
   - Generate Fernet keys in a trusted Python environment with cryptography:
     `python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
   - Set a unique bootstrap owner password. Do not reuse an email or cloud
     password.
   - Add the OpenAI API key only if the owner wants model/voice features enabled.
10. Start from repository root with `docker compose up -d` after the API image
    has been built and made available to the host. Review the Compose image
    configuration before using a registry image in place of the local build.
11. Verify `docker compose ps`, `docker compose logs --tail=100 api caddy`,
    and `curl -fsS https://YOUR_DOMAIN/health`.
12. Log in once with the bootstrap username/password, then remove the bootstrap
    username/password variables from the runtime environment and recreate the
    API container. Bootstrap is only for the first owner; never expose the
    password.

## Security and operational boundaries

- Keep the real `.env` out of Git. It contains API keys and encryption keys.
- Back up the Docker volume and encryption keys separately; encrypted databases
  cannot be recovered if their keys are lost. Encrypt backups and test restore.
- The SQLite-backed API is a single-host pilot. Do not mount the same SQLite
  database into multiple API replicas. A production multi-node system needs a
  managed PostgreSQL migration, durable queue, migrations, monitoring and
  tested recovery procedures.
- The clean deployment does not register specialist adapters or start a worker
  supervisor. Agent execution remains disabled until reviewed deployment
  bootstrap code and isolated worker hosts are added.
- `ULTRON_OPENAI_API_KEY` enables configured text and Live voice providers at
  startup. Without it, those endpoints correctly return service unavailable.
  API key billing and model access are controlled by the provider account.
- Configure TURN separately using `deploy/coturn/README.md`. Do not run a TURN
  relay on the 1 GiB free-tier VM.
- Do not expose the API port directly. Caddy is the only public HTTP entrypoint.
- Configure billing alerts, cloud snapshots/backups and OS security updates.
  Billing alerts are not spending caps. Add MFA and recovery procedures before
  using this beyond a private pilot.
- No Google Cloud project, billing account, VM, firewall rule, DNS record,
  payment method, API key or phone has been provisioned by this repository
  change.
