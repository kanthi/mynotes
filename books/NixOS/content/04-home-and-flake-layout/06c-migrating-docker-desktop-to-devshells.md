---
title: Migrating from Docker Desktop to Nix DevShells
---

# Migrating from Docker Desktop to Nix DevShells

Docker Desktop solves toolchain isolation by booting a Linux VM, layering an `overlayfs` root filesystem, and bind-mounting source trees across a VM boundary. On NixOS (and Linux hosts running Nix), that VM layer adds memory overhead, slows bind-mount I/O (`node_modules`, `target/`, `.venv/`), and obscures which exact package versions are installed inside `FROM ubuntu:24.04`.

Nix `devShells` replace the container *toolchain* layer with native `/nix/store` closures running directly on the host kernel, while rootless Podman or `process-compose` handle backing services and OCI runtime parity.

## What Moves to `devShell` vs. What Stays in OCI Containers

Separate *developer tooling* from *runtime environment parity*:

| Workload | Recommended Target | Rationale |
|---|---|---|
| Compilers, linters, CLIs (`go`, `cargo`, `terraform`, `kubectl`) | Nix `devShell` + `direnv` | Native filesystem speed, zero VM overhead, editor LSP integration |
| Local backing databases (PostgreSQL, Redis/Valkey, MinIO) | `process-compose` in `devShell` or rootless Podman | Ephemeral project-scoped data dir or fast OCI startup without Docker Desktop |
| Production container image builds | `pkgs.dockerTools.buildLayeredImage` | Reproducible layers built from the exact same `nixpkgs` pin as the `devShell` |
| Kernel/distro-specific integration tests (systemd, cgroups, multi-node) | Rootless Podman or NixOS VM tests | Requires isolated PID/mount/network namespaces |

## Step 1: Audit `Dockerfile` and `docker-compose.yml`

Consider a typical Docker Desktop setup for a web service:

```dockerfile
# Legacy Dockerfile.dev
FROM node:22-bookworm
RUN apt-get update && apt-get install -y postgresql-client jq curl
WORKDIR /app
```

```yaml
# Legacy docker-compose.yml
services:
  db:
    image: postgres:17
    environment:
      POSTGRES_PASSWORD: dev
    ports:
      - "5432:5432"
  cache:
    image: valkey/valkey:8
    ports:
      - "6379:6379"
```

In this setup, developers either run `docker compose run app` (suffering bind-mount latency and broken host editor LSPs) or install Node 22 globally on the host and run only `db` and `cache` in containers.

## Step 2: Replace the Dev Container with `flake.nix` + `process-compose`

To run both the toolchain and the backing databases natively without Docker Desktop, declare `postgresql`, `valkey`, and `process-compose` inside `devShells.<system>.default`. Scope data directories and Unix sockets to `$PWD/.data` so multiple repositories never collide on `/var/run/postgresql` or port `5432`:

```nix
# flake.nix
{
  description = "Web service devShell with native Postgres and Valkey";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";
  };

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system:
        f (import nixpkgs { inherit system; })
      );
    in
    {
      devShells = forAllSystems (pkgs:
        let
          pgStart = pkgs.writeShellApplication {
            name = "dev-postgres";
            runtimeInputs = [ pkgs.postgresql_17 ];
            text = ''
              export PGDATA="$PWD/.data/postgres"
              export PGHOST="$PWD/.data/sockets"
              mkdir -p "$PGDATA" "$PGHOST"

              if [ ! -f "$PGDATA/PG_VERSION" ]; then
                initdb -D "$PGDATA" --auth=trust --no-sync
              fi

              exec postgres -D "$PGDATA" -k "$PGHOST" -p 5432
            '';
          };

          valkeyStart = pkgs.writeShellApplication {
            name = "dev-valkey";
            runtimeInputs = [ pkgs.valkey ];
            text = ''
              mkdir -p "$PWD/.data/valkey"
              exec valkey-server --dir "$PWD/.data/valkey" --port 6379
            '';
          };
        in
        {
          default = pkgs.mkShellNoCC {
            packages = with pkgs; [
              nodejs_22
              pnpm
              postgresql_17
              valkey
              process-compose
              jq
              pgStart
              valkeyStart
            ];

            env = {
              PGHOST = "./.data/sockets";
              DATABASE_URL = "postgresql://postgres@localhost:5432/postgres";
              REDIS_URL = "redis://localhost:6379";
            };
          };
        });
    };
}
```

Pair the flake with a `process-compose.yaml` at the repo root:

```yaml
# process-compose.yaml
version: "0.5"
processes:
  postgres:
    command: dev-postgres
    readiness_probe:
      exec:
        command: pg_isready -h "$PWD/.data/sockets" -p 5432
      period_seconds: 2
  valkey:
    command: dev-valkey
    readiness_probe:
      exec:
        command: valkey-cli -p 6379 ping
      period_seconds: 2
```

Add `.data/` to `.gitignore`. Entering the directory with `direnv` loads Node 22, `psql`, and `process-compose`; running `process-compose up` starts PostgreSQL and Valkey with a TUI, health checks, and clean shutdown on `Ctrl-C`.

## Step 3: Keep Rootless Podman for True Container Needs

When a team still relies on third-party OCI images (for example, LocalStack, Temporal, or proprietary vendor containers), enable rootless Podman on NixOS with Docker CLI compatibility instead of running Docker Desktop:

```nix
# modules/roles/workstation.nix
{ pkgs, ... }:
{
  virtualisation.podman = {
    enable = true;
    dockerCompat = true;
    dockerSocket.enable = true;
    defaultNetwork.settings.dns_enabled = true;
  };

  environment.systemPackages = with pkgs; [
    podman-compose
  ];
}
```

> [!NOTE]
> `dockerCompat = true` provides a `docker` wrapper binary pointing at Podman, and `dockerSocket.enable = true` exposes `/run/podman/podman.sock` (or `/run/user/$UID/podman/podman.sock` rootless) so tools like `testcontainers` work without a privileged Docker daemon.

## Step 4: Build Production OCI Images from the Same Flake

Instead of maintaining a separate `Dockerfile` that drifts from `flake.nix`, generate minimal OCI images directly with `pkgs.dockerTools.buildLayeredImage`:

```nix
# Inside outputs forAllSystems
packages.container = pkgs.dockerTools.buildLayeredImage {
  name = "my-service";
  tag = "latest";
  contents = [ pkgs.cacert pkgs.nodejs_22 ];
  config = {
    Cmd = [ "${pkgs.nodejs_22}/bin/node" "/app/server.js" ];
    ExposedPorts."8080/tcp" = {};
  };
};
```

Load the resulting tarball directly into Podman without a registry:

```bash
nix build .#container
podman load < result
```

## Common Failure Modes

| Symptom | Root Cause | Resolution |
|---|---|---|
| `postgres` fails with `lock file "/run/postgresql/.s.PGSQL.5432.lock" could not be created` | `postgres` defaulted to system socket directory `/run/postgresql` | Pass `-k "$PGHOST"` pointing to `$PWD/.data/sockets` |
| Two projects conflict on port `5432` or `6379` | Both `process-compose.yaml` files bind the same default TCP port | Parameterize ports via `.envrc` or connect over Unix domain sockets (`PGHOST=$PWD/.data/sockets`) |
| `testcontainers` fails with `Cannot connect to the Docker daemon` | `DOCKER_HOST` is unset for rootless Podman user socket | Export `DOCKER_HOST=unix://$XDG_RUNTIME_DIR/podman/podman.sock` |
| `apt-get` habit leaves unpinned `latest` versions in docs | Image tags like `postgres:17` float over time | Pin `nixpkgs` in `flake.lock` so CI and every workstation run identical minor versions |
| `.data/` grows unbounded or breaks `git status` | Local database state is tracked or left unignored | Add `.data/` to `.gitignore` and provide a `just clean-data` target |
