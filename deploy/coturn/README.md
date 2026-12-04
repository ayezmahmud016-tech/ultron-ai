# Deploying the ULTRON TURN relay

This is an operator-run deployment artifact. Committing it does not start a
TURN server or expose any ports.

## Requirements

- A Linux host with Docker Engine and the Compose plugin.
- A stable public IPv4 address and a DNS name pointing to it.
- Firewall/NAT rules forwarding to this host.
- A long random shared secret (at least 32 characters).
- HTTPS on the ULTRON API host.

## Start coturn

Run from this directory with secrets supplied through the deployment environment
or a protected secret manager (never commit a .env file):

```sh
export TURN_SHARED_SECRET="$(openssl rand -hex 32)"
export TURN_REALM="turn.example.com"
docker compose up -d
```

Use the exact same TURN_SHARED_SECRET as the ULTRON API's
ULTRON_TURN_SHARED_SECRET. Configure the API environment:

```sh
ULTRON_TURN_URLS=turn:turn.example.com:3478?transport=udp,turn:turn.example.com:3478?transport=tcp
ULTRON_TURN_SHARED_SECRET=<same-secret-from-secret-manager>
ULTRON_TURN_CREDENTIAL_TTL_SECONDS=600
```

Do not paste the secret into GitHub, source code, chat, Android resources, or
the APK. Supply it independently to the API and TURN host using a secret
manager or protected service environment.

## Firewall

Allow inbound UDP and TCP 3478, plus UDP 49160-49200 to the TURN host. Confirm
the host's public address and relay reachability from an external network.
This starter uses non-TLS TURN transport. For production, configure TLS with
valid certificates and publish a turns: endpoint; do not claim encrypted TURN
transport until that is separately configured and tested.

## Validation

1. Start coturn and inspect container logs for startup errors.
2. Confirm the API returns `turn_configured: true` from the authenticated
   `GET /v1/voice/ice-servers` endpoint (never share the response publicly:
   it contains temporary credentials).
3. Test a WebRTC session from a restrictive external network and verify that
   the selected candidate pair is relayed.
4. Rotate the shared secret on both services if it is exposed.

The repository automation cannot create DNS records, open a cloud firewall,
deploy to an unknown server, or verify public relay reachability. Those require
the actual deployment host/provider and owner-controlled infrastructure.
