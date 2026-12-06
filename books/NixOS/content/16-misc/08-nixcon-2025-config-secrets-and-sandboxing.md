# NixCon 2025: configuration patterns, secrets and sandboxing

Production NixOS deployments fail most often at three boundaries: module composition that triggers infinite recursion, secrets that leak into the world-readable `/nix/store`, and build or runtime sandboxes that either break legitimate workloads or leave excessive host privileges exposed. The patterns refined across 2025–2026 address all three using lazy module boundaries, kernel-backed credential passing, and strict namespace isolation.

## Configuration patterns and module composition

The NixOS module system merges attribute sets lazily across all imported files before evaluating final option values. When configuration grows beyond a single host, two structural problems dominate: passing arguments into modules without breaking evaluation, and composing reusable host aspects without creating circular dependencies.

### Typed options vs `specialArgs`

`specialArgs` injects values directly into the module function header (`{ pkgs, lib, inputs, ... }:`), bypassing the module system's type-checking and `imports` resolution. Because `specialArgs` is available before `config` is computed, it is safe to use in `imports = [ ... ]`. However, overusing `specialArgs` hides dependencies and prevents `mkOverride` or `mkDefault` from working.

For values that configure module behavior (such as a host's domain name, role flags, or network topology), define typed `options` instead of passing raw records via `specialArgs`:

```nix
# modules/host-identity.nix
{ lib, config, ... }:
{
  options.site.identity = {
    domain = lib.mkOption {
      type = lib.types.str;
      description = "Primary FQDN suffix for services on this host.";
    };
    environment = lib.mkOption {
      type = lib.types.enum [ "prod" "staging" "dev" ];
      default = "prod";
    };
  };

  config = {
    networking.domain = config.site.identity.domain;
    services.caddy.virtualHosts."status.${config.site.identity.domain}".extraConfig = ''
      respond "ok (${config.site.identity.environment})" 200
    '';
  };
}
```

### Aspect-oriented composition and `deferredModule`

Rather than maintaining a rigid hierarchy of `roles/web.nix` and `profiles/base.nix` files, modern `flake-parts` and dendritic setups export reusable `nixosModules` as self-contained aspects (for example, `aspects.observability`, `aspects.wireguard-mesh`). When an aspect needs to pass a parameterized NixOS module through an option—such as a container definition or a microVM guest—use `lib.types.deferredModule`:

```nix
{ lib, ... }:
{
  options.site.guestBase = lib.mkOption {
    type = lib.types.deferredModule;
    default = {
      services.openssh.enable = true;
      nix.settings.experimental-features = [ "nix-command" "flakes" ];
    };
    description = "Base NixOS module forwarded to every declarative guest.";
  };
}
```

`deferredModule` defers type-checking and evaluation until the target system's `evalModules` call merges it, avoiding premature `pkgs` or `config` binding. See [the module system](../08-internals/02-module-system-deep.md) for the underlying fixed-point evaluation order.

### Failure modes in module composition

- **Infinite recursion from `imports` depending on `config`**: `imports` must be known before `config` can be evaluated. Writing `imports = lib.optional config.services.nginx.enable ./nginx-hardening.nix;` forces `config` while computing `imports`, deadlocking the fixed point. Always import the module unconditionally and gate its body with `config = lib.mkIf cfg.enable { ... };`.
- **Conditional `mkMerge` at the top level**: Returning `lib.mkIf cond { imports = [ ... ]; }` fails because `imports` cannot sit inside `mkIf`. Keep `imports` at the top level and place `mkIf` inside `config`.
- **Non-deterministic `builtins.readDir` imports**: Auto-importing every `.nix` file in a directory can accidentally pull in `_draft.nix` or editor swap files. Filter explicitly with `lib.hasSuffix ".nix"` and exclude leading underscores (`!lib.hasPrefix "_"`).

## Secrets management without store leakage

Every file written to `/nix/store` is readable by every local user and every unprivileged process (`0444` or `0555`), and every derivation input is recorded in world-readable `.drv` files. Calling `builtins.readFile ./secret.key` inside a Nix expression copies plaintext secret material directly into the store and bakes it into the evaluation cache.

> [!CAUTION]
> Never use `builtins.readFile`, `pkgs.writeText`, or `environment.etc.*.text` for private keys, API tokens, or database passwords. Even if you delete the file later, it remains in `/nix/store` until garbage-collected and in remote binary caches if uploaded.

### At-rest encryption vs runtime credential injection

Production NixOS hosts separate **encrypted-at-rest** blobs (safe to commit to Git and copy to `/nix/store`) from **runtime plaintext** (decrypted only during activation or service startup into `tmpfs`):

| Mechanism | Trust root | Plaintext location | Best suited for |
| :--- | :--- | :--- | :--- |
| `agenix` | Host SSH Ed25519 key or `age` key | `/run/agenix/<name>` (`tmpfs`) | Small teams, Git-backed secrets without KMS |
| `sops-nix` | `age`, PGP, AWS/GCP KMS, Vault | `/run/secrets/<name>` (`tmpfs`) | Multi-key rotation, YAML/JSON structured secrets |
| `systemd-creds` | Host TPM2 + `/var/lib/systemd/credential.secret` | Kernel-managed private mount per unit | `DynamicUser=true` services, zero-disk-leakage units |
| `vault-agent` | AppRole / SPIFFE / OIDC token | `/run/vault/<name>` (`tmpfs`) | Short-lived dynamic DB/TLS leases |

For detailed setups of the two primary NixOS secret tools, see [the secrets problem](../05-services-and-security/01-secrets-problem.md), [sops-nix](../05-services-and-security/02-sops-nix.md), and [agenix](../05-services-and-security/03-agenix.md).

### Systemd `LoadCredential` and `DynamicUser=true`

Systemd's `LoadCredential=` and `LoadCredentialEncrypted=` solve a classic ownership problem: when a unit runs with `DynamicUser=true`, its UID is allocated ephemerally at start time, so you cannot `chown` a secret file to it ahead of time. Systemd reads the credential as PID 1 before dropping privileges and exposes it read-only under `$CREDENTIALS_DIRECTORY`:

```nix
{ config, pkgs, ... }:
{
  sops.secrets.api_token = {
    mode = "0400";
    owner = "root";
  };

  systemd.services.webhook-relay = {
    description = "Stateless webhook relay";
    wantedBy = [ "multi-user.target" ];
    after = [ "network-online.target" ];
    wants = [ "network-online.target" ];
    serviceConfig = {
      DynamicUser = true;
      LoadCredential = "api_token:${config.sops.secrets.api_token.path}";
      ExecStart = pkgs.writeShellScript "webhook-relay-start" ''
        set -euo pipefail
        TOKEN="$(< "$CREDENTIALS_DIRECTORY/api_token")"
        exec ${pkgs.curl}/bin/curl -fsS -H "Authorization: Bearer $TOKEN" https://example.invalid/ping
      '';
    };
  };
}
```

Because `LoadCredential` is resolved by systemd as root, `sops.secrets.api_token` can stay owned by `root:root` with `0400` permissions while the unprivileged dynamic service reads `$CREDENTIALS_DIRECTORY/api_token` without ever seeing `/run/secrets`.

### Failure modes in secrets provisioning

- **Activation ordering race**: If a systemd service starts before `sops-nix` or `agenix` activation populates `/run/secrets`, `LoadCredential` fails with `ENOENT`. On NixOS, `sops-nix` runs during stage-2 activation before `systemd` starts new units, but if a secret path is overridden to a custom location or a service uses `DefaultDependencies=false`, explicitly order `after = [ "sops-nix.service" ]` (when using systemd-based activation) or verify the path exists.
- **Inspecting credentials via `systemctl show`**: `Environment=` and `EnvironmentFile=` values are visible to any user running `systemctl show` or reading `/proc/<pid>/environ` (with appropriate permissions). Always pass secrets via `LoadCredential=` or file paths, never `Environment=`.
- **Encrypting to stale host keys**: Reinstalling a host regenerates `/etc/ssh/ssh_host_ed25519_key`. If you forget to rekey `agenix` or `.sops.yaml` with the new public key, `nixos-rebuild switch` fails during activation when decryption returns `no identity matched`.

## Sandboxing builds and runtime services

Nix isolates **build-time** execution using Linux namespaces, while systemd isolates **runtime** services using kernel capabilities, mount namespaces, and seccomp-bpf filters.

### Build-time sandbox mechanics

With `nix.settings.sandbox = true` (the default on NixOS), `nix-daemon` spawns each builder inside fresh mount, PID, IPC, UTS, user, and network namespaces:

1. **Mount namespace**: Only explicitly declared `buildInputs` in `/nix/store`, `/build` (the temporary build directory), and minimal device nodes (`/dev/null`, `/dev/urandom`, `/dev/pts`) are visible.
2. **Network namespace**: Only loopback (`127.0.0.1` / `::1`) exists for standard derivations. Only fixed-output derivations (FODs, which declare `outputHash` and `outputHashAlgo`) receive host network access, because their output is cryptographically pinned before any downstream derivation consumes it.
3. **User namespace**: Builds run as unprivileged `nixbld*` UIDs (or dynamically allocated UIDs when `auto-allocate-uids = true`).

Verify your daemon's active sandbox configuration:

```bash
nix show-config | grep -E '^(sandbox|sandbox-fallback|extra-sandbox-paths|auto-allocate-uids)'
```

> [!WARNING]
> Adding host directories (such as `/etc/ssl/certs` or `/var/run/docker.sock`) to `nix.settings.extra-sandbox-paths` breaks build purity and can leak host credentials or state into derivations. Only use `extra-sandbox-paths` on isolated, single-purpose builders when hardware access (for example, a GPU device node) is strictly required.

### Runtime service sandboxing with systemd

Even a memory-safe binary built reproducibly by Nix can be compromised through parser bugs or misconfiguration. Harden every custom `systemd.services.<name>.serviceConfig` unit and audit it with `systemd-analyze security`:

```nix
{ pkgs, ... }:
{
  systemd.services.metrics-exporter = {
    description = "Prometheus exporter";
    wantedBy = [ "multi-user.target" ];
    serviceConfig = {
      ExecStart = "${pkgs.prometheus-node-exporter}/bin/node_exporter";
      DynamicUser = true;
      NoNewPrivileges = true;
      ProtectSystem = "strict";
      ProtectHome = true;
      PrivateTmp = true;
      PrivateDevices = true;
      ProtectKernelTunables = true;
      ProtectKernelModules = true;
      ProtectControlGroups = true;
      RestrictAddressFamilies = [ "AF_INET" "AF_INET6" "AF_UNIX" ];
      RestrictNamespaces = true;
      LockPersonality = true;
      MemoryDenyWriteExecute = true;
      CapabilityBoundingSet = "";
      SystemCallArchitectures = "native";
      SystemCallFilter = [ "@system-service" "~@privileged" "~@resources" ];
    };
  };
}
```

Measure the resulting exposure score on a running host:

```bash
systemd-analyze security metrics-exporter.service
```

Target a score below `2.0` (`SAFE`). See [service hardening](../05-services-and-security/04-hardening.md) for per-directive trade-offs on services that need JIT compilation (`MemoryDenyWriteExecute = false`) or raw sockets (`AF_PACKET`).

### Failure modes in sandboxing

- **Networked FODs failing behind corporate proxies**: Because FODs run inside a chroot/mount namespace, they cannot read `/etc/ssl/certs` unless `SSL_CERT_FILE` is provided by `cacert` or `nix.settings.ssl-cert-file`, and proxy variables (`HTTPS_PROXY`) are stripped unless listed in `nix.settings.impure-env` or `nix.envVars`.
- **`MemoryDenyWriteExecute = true` crashing JIT runtimes**: V8 (Node.js, Deno), LuaJIT, and JVM workloads allocate `PROT_WRITE | PROT_EXEC` memory mappings and fail immediately with `SIGSEGV` or `EPERM` when `MemoryDenyWriteExecute` is enabled. Disable it selectively for JIT-based services while keeping `SystemCallFilter` and `ProtectSystem = "strict"` intact.
- **`RestrictNamespaces = true` breaking nested sandboxes**: Tools like `bubblewrap` (`bwrap`), Podman, or Chromium's internal sandbox require `CLONE_NEWUSER` / `CLONE_NEWNS`. Setting `RestrictNamespaces = true` blocks them with `EPERM`; either omit `RestrictNamespaces` or restrict it to `RestrictNamespaces = "user mnt net pid"`.
