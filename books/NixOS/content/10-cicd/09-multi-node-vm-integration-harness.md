---
title: Automated Multi-Node NixOS VM Integration Test Harness
---

# Automated Multi-Node NixOS VM Integration Test Harness

Unit tests and `nix eval` cannot catch a firewall rule that drops WireGuard UDP packets, a `systemd` unit that attempts to bind an encrypted mesh IP before `wg0` finishes configuring, or a TLS certificate missing a Subject Alternative Name (SAN). Booting your real NixOS modules inside `pkgs.testers.runNixOSTest` solves this by instantiating a multi-node virtualized stack in CI—complete with **API**, **NATS + PostgreSQL**, and **client** VMs—and failing the build automatically on any connectivity, TLS, or failover regression.

```text
┌───────────────────┐       HTTPS (TLS)        ┌───────────────────┐
│   client node     │ ───────────────────────▶ │     api node      │
│  192.168.1.30     │                          │   10.77.0.11/24   │
└───────────────────┘                          └─────────┬─────────┘
                                                         │ WireGuard wg0 (UDP 51820)
                                                         │ + TLS (NATS / Postgres)
                                                         ▼
                                               ┌───────────────────┐
                                               │     data node     │
                                               │ NATS JetStream +  │
                                               │   PostgreSQL 17   │
                                               │   10.77.0.20/24   │
                                               └───────────────────┘
```

## Generating Deterministic Offline Test PKI and WireGuard Keys

Because `runNixOSTest` runs inside a networkless Nix sandbox, all TLS certificates and WireGuard test keys must be synthesized hermetically inside a derivation and clearly segregated from production secrets. Never store real `sops` or `age` private keys inside test fixtures.

The following helper derivation generates an isolated test Certificate Authority (CA), signed server/client leaf certificates with SANs matching both internal mesh IPs and hostnames, and static test-only WireGuard keypairs:

```nix
# tests/lib/mk-test-pki.nix
{ pkgs }:

pkgs.runCommand "test-pki-and-wg-fixtures" {
  nativeBuildInputs = [ pkgs.openssl pkgs.wireguard-tools ];
} ''
  mkdir -p "$out"/{ca,api,data,wg}

  # 1. Generate throwaway test CA
  openssl req -x509 -newkey ed25519 -nodes -days 30 \
    -keyout "$out/ca/ca.key" \
    -out "$out/ca/ca.crt" \
    -subj "/CN=NixOS-CI-Test-CA"

  # 2. Issue TLS certificate for data node (Postgres + NATS on 10.77.0.20)
  cat > data-ext.cnf <<'EOF'
  subjectAltName = DNS:data,DNS:data.mesh.test,IP:10.77.0.20
  extendedKeyUsage = serverAuth,clientAuth
  EOF
  openssl req -newkey ed25519 -nodes \
    -keyout "$out/data/tls.key" -out data.csr -subj "/CN=data.mesh.test"
  openssl x509 -req -in data.csr -CA "$out/ca/ca.crt" -CAkey "$out/ca/ca.key" \
    -CAcreateserial -out "$out/data/tls.crt" -days 30 -extfile data-ext.cnf

  # 3. Issue TLS certificate for api node (client ingress + upstream client cert)
  cat > api-ext.cnf <<'EOF'
  subjectAltName = DNS:api,IP:192.168.1.2,IP:10.77.0.11
  extendedKeyUsage = serverAuth,clientAuth
  EOF
  openssl req -newkey ed25519 -nodes \
    -keyout "$out/api/tls.key" -out api.csr -subj "/CN=api"
  openssl x509 -req -in api.csr -CA "$out/ca/ca.crt" -CAkey "$out/ca/ca.key" \
    -CAcreateserial -out "$out/api/tls.crt" -days 30 -extfile api-ext.cnf

  # 4. Generate static test-only WireGuard keys (never used outside sandbox)
  wg genkey | tee "$out/wg/api.key" | wg pubkey > "$out/wg/api.pub"
  wg genkey | tee "$out/wg/data.key" | wg pubkey > "$out/wg/data.pub"
  chmod 0644 "$out/data/tls.crt" "$out/api/tls.crt" "$out/ca/ca.crt"
''
```

> [!WARNING]
> Because files inside `$out` live in `/nix/store`, store-resident keys are appropriate **only** for ephemeral VM tests. In real deployments, provision keys via `sops-nix` or `agenix` into `/run/secrets/` and verify that `testScript` exercises the exact file paths (`${cfg.tlsCertFile}`) exposed by your production NixOS modules.

## Defining the Multi-Node Stack in `runNixOSTest`

Wire three NixOS nodes (`data`, `api`, and `client`) inside `tests/stack-integration.nix`:

- **`data`**: Runs `services.postgresql` (TLS + `scram-sha-256`) and `services.nats` with JetStream enabled (`jetstream = true`) and TLS configured, listening exclusively on its WireGuard IP (`10.77.0.20`).
- **`api`**: Joins the WireGuard mesh (`10.77.0.11`), starts a local HTTP/TLS API facade after `wg0` comes up, persists incoming events to PostgreSQL, and publishes messages to a durable NATS JetStream stream.
- **`client`**: Sits outside the WireGuard mesh on the VDE LAN (`eth1`), validates the API's TLS certificate against the test CA, triggers writes, and verifies that direct access to Postgres (`5432`) and NATS (`4222`) over `eth1` is blocked by `nftables`.

```nix
# tests/stack-integration.nix
{ pkgs, apiPackage }:
let
  pki = import ./lib/mk-test-pki.nix { inherit pkgs; };
  wgApiPub = pkgs.lib.strings.trim (builtins.readFile "${pki}/wg/api.pub");
  wgDataPub = pkgs.lib.strings.trim (builtins.readFile "${pki}/wg/data.pub");

  mkWireGuardNode = { localWgIp, peerWgIp, peerPubKey, peerLanHost, privKeyPath }: {
    networking.nftables.enable = true;
    networking.firewall.enable = false;

    networking.wireguard.interfaces.wg0 = {
      ips = [ "${localWgIp}/24" ];
      listenPort = 51820;
      privateKeyFile = privKeyPath;
      peers = [
        {
          publicKey = peerPubKey;
          allowedIPs = [ "${peerWgIp}/32" ];
          endpoint = "${peerLanHost}:51820";
          persistentKeepalive = 5;
        }
      ];
    };
  };
in
pkgs.testers.runNixOSTest {
  name = "api-nats-postgres-wireguard-failover";

  # Share one nixpkgs evaluation across all three nodes
  node.pkgs = pkgs;

  nodes = {
    data = { pkgs, ... }: {
      imports = [
        (mkWireGuardNode {
          localWgIp = "10.77.0.20";
          peerWgIp = "10.77.0.11";
          peerPubKey = wgApiPub;
          peerLanHost = "api";
          privKeyPath = "${pki}/wg/data.key";
        })
      ];

      virtualisation = {
        memorySize = 1536;
        cores = 2;
        emptyDiskImages = [ 512 ];
      };

      # Mount persistent test disk so data.crash() preserves WAL and JetStream state
      fileSystems."/var/lib" = {
        device = "/dev/vdb";
        fsType = "ext4";
        autoFormat = true;
      };

      # Grant postgres and nats shared read access to staged TLS keys
      users.groups.keys.members = [ "postgres" "nats" ];

      # Stage TLS keypair with restricted ownership at boot
      systemd.tmpfiles.rules = [
        "d /run/data-tls 0755 root root -"
        "C /run/data-tls/tls.crt 0444 root root - ${pki}/data/tls.crt"
        "C /run/data-tls/tls.key 0440 root keys - ${pki}/data/tls.key"
        "C /run/data-tls/ca.crt  0444 root root - ${pki}/ca/ca.crt"
      ];

      services.postgresql = {
        enable = true;
        package = pkgs.postgresql_17;
        enableTCPIP = true;
        ensureDatabases = [ "telemetry" ];
        ensureUsers = [{
          name = "api_user";
          ensureDBOwnership = true;
        }];
        settings = {
          listen_addresses = pkgs.lib.mkForce "10.77.0.20,127.0.0.1";
          ssl = true;
          ssl_cert_file = "/run/data-tls/tls.crt";
          ssl_key_file = "/run/data-tls/tls.key";
          ssl_ca_file = "/run/data-tls/ca.crt";
          password_encryption = "scram-sha-256";
        };
        authentication = ''
          hostssl telemetry api_user 10.77.0.11/32 trust
          local   all       all                    peer
        '';
      };

      services.nats = {
        enable = true;
        jetstream = true;
        dataDir = "/var/lib/nats";
        settings = {
          host = "10.77.0.20";
          port = 4222;
          http_port = 8222;
          tls = {
            cert_file = "/run/data-tls/tls.crt";
            key_file = "/run/data-tls/tls.key";
            ca_file = "/run/data-tls/ca.crt";
            verify = true;
          };
          jetstream = {
            max_mem = "128M";
            max_file = "256M";
          };
        };
      };

      # Wait for wg0 IP assignment before binding Postgres and NATS to 10.77.0.20
      systemd.services.postgresql = {
        after = [ "wireguard-wg0.service" ];
        wants = [ "wireguard-wg0.service" ];
      };
      systemd.services.nats = {
        after = [ "wireguard-wg0.service" ];
        wants = [ "wireguard-wg0.service" ];
      };

      networking.nftables.ruleset = ''
        table inet filter {
          chain input {
            type filter hook input priority filter; policy drop;
            iifname "lo" accept
            ct state established,related accept
            iifname "eth1" udp dport 51820 accept
            iifname "wg0" tcp dport { 4222, 5432, 8222 } accept
          }
        }
      '';
    };

    api = { pkgs, ... }: {
      imports = [
        (mkWireGuardNode {
          localWgIp = "10.77.0.11";
          peerWgIp = "10.77.0.20";
          peerPubKey = wgDataPub;
          peerLanHost = "data";
          privKeyPath = "${pki}/wg/api.key";
        })
      ];

      virtualisation.memorySize = 1024;

      systemd.services.stack-api = {
        description = "API Service over WireGuard + TLS";
        wantedBy = [ "multi-user.target" ];
        after = [ "network-online.target" "wireguard-wg0.service" ];
        wants = [ "network-online.target" "wireguard-wg0.service" ];
        serviceConfig = {
          ExecStart = pkgs.lib.concatStringsSep " " [
            "${apiPackage}/bin/stack-api"
            "--listen 0.0.0.0:8443"
            "--tls-cert ${pki}/api/tls.crt"
            "--tls-key ${pki}/api/tls.key"
            "--ca-cert ${pki}/ca/ca.crt"
            "--pg-dsn 'postgres://api_user@10.77.0.20:5432/telemetry?sslmode=verify-full&sslrootcert=${pki}/ca/ca.crt'"
            "--nats-url tls://10.77.0.20:4222"
          ];
          Restart = "always";
          RestartSec = "2s";
        };
      };

      networking.nftables.ruleset = ''
        table inet filter {
          chain input {
            type filter hook input priority filter; policy drop;
            iifname "lo" accept
            ct state established,related accept
            iifname "eth1" udp dport 51820 accept
            iifname "eth1" tcp dport 8443 accept
          }
        }
      '';
    };

    client = { pkgs, ... }: {
      environment.systemPackages = with pkgs; [ curl jq openssl natscli ];
      security.pki.certificateFiles = [ "${pki}/ca/ca.crt" ];
    };
  };
```

## Writing Determinative Failover and Regression Subtests

A production CI test script must test three axes: **transport encryption** (WireGuard handshakes and TLS enforcement), **end-to-end persistence** (API -> NATS JetStream + Postgres), and **fault-tolerance/failover** (unexpected restarts and crash recovery). Wrap assertions in a `try/except` diagnostics helper so CI logs immediately show `journalctl` and `wg show` output on failure:

```nix
  testScript = ''
    def dump_diagnostics():
        for node in (data, api):
            print(f"=== {node.name} wg0 ===")
            print(node.execute("wg show wg0 || true")[1])
            print(f"=== {node.name} journal tail ===")
            print(node.execute("journalctl -n 60 --no-pager || true")[1])

    start_all()

    try:
        data.wait_for_unit("wireguard-wg0.service")
        data.wait_for_unit("postgresql.service")
        data.wait_for_unit("nats.service")
        api.wait_for_unit("wireguard-wg0.service")
        api.wait_for_unit("stack-api.service")
        api.wait_for_open_port(8443)

        with subtest("WireGuard tunnel establishes handshake between api and data"):
            api.wait_until_succeeds(
                "wg show wg0 latest-handshakes | awk '$2 > 0 { found=1 } END { exit !found }'"
            )
            api.succeed("ping -c 2 -W 2 10.77.0.20")

        with subtest("TLS handshake and end-to-end API write to Postgres and NATS"):
            client.succeed(
                "openssl s_client -connect api:8443 -CAfile /etc/ssl/certs/ca-bundle.crt </dev/null"
            )
            resp = client.succeed(
                "curl -fsS -X POST https://api:8443/events "
                "-H 'Content-Type: application/json' "
                "-d '{\"event_id\":\"evt-001\",\"payload\":\"nominal\"}'"
            )
            assert "accepted" in resp

            # Verify durable state landed in both PostgreSQL and NATS JetStream
            pg_count = data.succeed(
                "su - postgres -c \"psql -tAc \\\"SELECT count(*) FROM events WHERE event_id='evt-001';\\\" telemetry\""
            ).strip()
            assert pg_count == "1", f"Expected 1 Postgres row, got {pg_count}"
            js_info = data.succeed(
                "nats stream info EVENTS --server tls://10.77.0.20:4222 "
                "--tlscert=/run/data-tls/tls.crt --tlskey=/run/data-tls/tls.key --tlsca=/run/data-tls/ca.crt -j"
            )
            assert '"messages": 1' in js_info or '"messages":1' in js_info

        with subtest("Failover: data node hard crash recovers WireGuard, NATS, and Postgres"):
            data.crash()
            data.start()
            data.wait_for_unit("postgresql.service")
            data.wait_for_unit("nats.service")

            # API must reconnect over re-established WireGuard and process new writes
            api.wait_until_succeeds("curl -fsS https://api:8443/healthz")
            client.succeed(
                "curl -fsS -X POST https://api:8443/events "
                "-H 'Content-Type: application/json' "
                "-d '{\"event_id\":\"evt-002\",\"payload\":\"post-failover\"}'"
            )
            total_rows = data.succeed(
                "su - postgres -c \"psql -tAc \\\"SELECT count(*) FROM events;\\\" telemetry\""
            ).strip()
            assert total_rows == "2", f"Expected 2 rows after crash recovery, got {total_rows}"

        with subtest("Negative regression gate: firewall blocks direct LAN access to NATS and Postgres"):
            client.fail("nc -z -w 2 data 5432")
            client.fail("nc -z -w 2 data 4222")
            client.fail("curl -fsS --max-time 2 http://api:8443/healthz")

    except Exception:
        dump_diagnostics()
        raise
  '';
}
```

## Wiring the Harness into CI to Fail on Regression

Expose the test derivation directly under `checks.x86_64-linux.stack-integration` in `flake.nix`. Any failing subtest—whether a broken WireGuard peer key, expired test certificate, opened port in `nftables`, or stalled failover reconnect—returns a non-zero exit code from `nix build` and blocks pull requests from merging.

```yaml
# .github/workflows/integration-tests.yml
name: VM Integration Harness
on:
  pull_request:
  push:
    branches: [main]

jobs:
  vm-stack-test:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - uses: DeterminateSystems/nix-installer-action@v17
      - uses: DeterminateSystems/magic-nix-cache-action@v13

      - name: Verify KVM availability on runner
        run: test -w /dev/kvm

      - name: Run multi-node NixOS VM integration harness
        run: |
          nix run nixpkgs#nix-fast-build -- \
            --flake .#checks.x86_64-linux \
            --no-nom \
            --skip-cached
```

When a CI failure needs interactive investigation locally, launch the exact same topology with `.driverInteractive`:

```bash
nix build .#checks.x86_64-linux.stack-integration.driverInteractive
./result/bin/nixos-test-driver --interactive
```

> [!TIP]
> When modeling active/passive HA failover (such as Patroni + PostgreSQL or a 3-node NATS JetStream cluster), add `data1`, `data2`, and `data3` to `nodes`, assert quorum writes succeed with `data1` crashed (`data1.crash()`), and confirm writes continue routing through `data2` within your failover SLO.

## Failure Modes and Mitigations

| Failure Mode | Symptom | Root Cause | Mitigation |
| :--- | :--- | :--- | :--- |
| **`postgresql` or `nats` fails to start on boot** | `Cannot assign requested address` for `10.77.0.20` | Daemon started before `wireguard-wg0.service` assigned IP | Add `after = [ "wireguard-wg0.service" ];` and `wants = [ "wireguard-wg0.service" ];` |
| **Crash recovery subtest loses state** | `SELECT count(*)` returns `0` after `data.crash()` | Default `runNixOSTest` root `/` uses ephemeral `tmpfs` | Attach a virtual disk (`emptyDiskImages`) mounted at `/var/lib` |
| **CI evaluation OOM on multi-node test** | Runner exits `137` before booting QEMU | Each node evaluated an independent copy of `nixpkgs` | Set `node.pkgs = pkgs;` once at top level of `runNixOSTest` |
| **NATS or Postgres hangs inside VM** | OOM killer terminates `nats-server` or `postgres` silently | Default `1024` MiB VM memory too small for JetStream + PG shared buffers | Raise `virtualisation.memorySize = 1536;` (or `2048`) on the `data` node |
| **False timeouts on headless runners** | `wait_for_unit` times out after 90s | Runner lacks `/dev/kvm` and fell back to slow software TCG | Gate CI on `/dev/kvm` runners or route via `requiredSystemFeatures = [ "kvm" ]` |

## Related Chapters

- [Testing in CI Pipelines](05-testing-in-ci-pipelines.md) covers the three-tier Nix verification pyramid and `nix-fast-build`.
- [systemd-nspawn Test Backend](08-systemd-nspawn-test-backend.md) compares lightweight container testing when `/dev/kvm` is unavailable.
- [nixosTest](../07-ops-and-fleet/08-nixos-tests.md) and [More testing patterns](../07-ops-and-fleet/09-more-tests.md) cover foundational `runNixOSTest` primitives and pure Nix unit tests.
