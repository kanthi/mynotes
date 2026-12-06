---
title: Podman and Docker patterns
---

# Podman and Docker patterns

Many third-party services ship only as OCI container images rather than native Nixpkgs derivations. On NixOS, you can run these workloads declaratively through `virtualisation.oci-containers`, choose between daemonless Podman (with rootless support) and Docker's `dockerd`, or eliminate `Dockerfile` drift altogether by building deterministic OCI images with `pkgs.dockerTools.buildLayeredImage`.

## Podman vs. Docker on NixOS

| Feature | Podman (`virtualisation.podman`) | Docker (`virtualisation.docker`) |
| :--- | :--- | :--- |
| **Architecture** | Daemonless fork/exec (`crun` + `conmon`) | Central `dockerd` + `containerd` daemon |
| **Rootless mode** | Native per-user namespaces (`subUidRanges`) | Supported via `virtualisation.docker.rootless` |
| **Networking** | `netavark` + `aardvark-dns` (built-in) | `docker0` bridge + embedded DNS (`127.0.0.11`) |
| **Docker CLI / API** | `dockerCompat = true` + `/run/podman/podman.sock` | Native `/run/docker.sock` |
| **Systemd integration** | First-class (`podman-<name>.service` / Quadlet) | Managed by `dockerd` or `oci-containers` |

For new NixOS hosts, Podman is the preferred backend because each container runs as a direct child of its `systemd` unit rather than under a monolithic root daemon.

## Declarative OCI containers with `virtualisation.oci-containers`

NixOS's `virtualisation.oci-containers` module generates a dedicated `podman-<name>.service` (or `docker-<name>.service`) systemd unit for each declared container. Always pin images by immutable `@sha256:...` digest in production so a container restart never silently pulls a different upstream build.

```nix
{ config, pkgs, ... }:
{
  virtualisation.podman = {
    enable = true;
    dockerCompat = true;
    # Enable aardvark-dns on default podman network for container-name resolution
    defaultNetwork.settings.dns_enabled = true;
    # Prune dangling images and stopped containers weekly
    autoPrune = {
      enable = true;
      dates = "weekly";
      flags = [ "--all" ];
    };
  };

  virtualisation.oci-containers = {
    backend = "podman";
    containers.meilisearch = {
      image = "docker.io/getmeili/meilisearch@sha256:9f3c3c9f5b4e4c7f6f4c3c9f5b4e4c7f6f4c3c9f5b4e4c7f6f4c3c9f5b4e4c7f";
      ports = [ "127.0.0.1:7700:7700" ];
      volumes = [
        "/var/lib/meilisearch:/meili_data"
      ];
      # Inject secrets from sops-nix/agenix at runtime; never in `environment`
      environmentFiles = [
        config.sops.secrets."meilisearch/env".path
      ];
      extraOptions = [
        "--cap-drop=ALL"
        "--security-opt=no-new-privileges:true"
        "--health-cmd=curl -f http://localhost:7700/health || exit 1"
        "--health-interval=30s"
      ];
    };
  };

  # Ensure persistent host volume exists with correct ownership before container start
  systemd.tmpfiles.rules = [
    "d /var/lib/meilisearch 0750 root root -"
  ];
}
```

> [!WARNING]
> Never bind container ports with `"7700:7700"` when a reverse proxy sits in front of them. Docker and Podman insert `iptables`/`nftables` `PREROUTING` DNAT rules that can bypass host `INPUT` firewall rules on `0.0.0.0`. Always bind internal containers to loopback (`"127.0.0.1:7700:7700"`).

## Rootless Podman for unprivileged isolation

Running rootful containers means a container-escape vulnerability still lands on UID 0 on the host. Rootless Podman maps container UID 0 to an unprivileged user namespace on the host:

```nix
{ ... }:
{
  users.users.svc-oci = {
    isNormalUser = true;
    linger = true; # Keep user systemd manager running without an active login session
    subUidRanges = [{ startUid = 100000; count = 65536; }];
    subGidRanges = [{ startGid = 100000; count = 65536; }];
  };

  virtualisation.podman.enable = true;

  # Allow rootless containers to bind ports >= 80 only if not fronted by Caddy/Nginx
  # boot.kernel.sysctl."net.ipv4.ip_unprivileged_port_start" = 80;
}
```

With `linger = true`, user-level Quadlet units placed in `/home/svc-oci/.config/containers/systemd/*.container` (managed via Home Manager or `systemd.user.services`) start automatically at boot without root privileges.

## Building reproducible OCI images with Nix

Traditional `Dockerfile` builds depend on mutable `apt-get` or `apk` repositories and produce bloated layers. `pkgs.dockerTools.buildLayeredImage` builds a reproducible, minimal OCI tarball directly from Nix derivations—with no Docker daemon required:

```nix
{ pkgs ? import <nixpkgs> {} }:

pkgs.dockerTools.buildLayeredImage {
  name = "my-api";
  tag = "v1.4.0";

  contents = [
    pkgs.cacert
    pkgs.tzdata
  ];

  config = {
    Cmd = [ "${pkgs.hello}/bin/hello" ];
    User = "65534:65534"; # nobody
    ExposedPorts = {
      "8080/tcp" = {};
    };
    Env = [
      "SSL_CERT_FILE=${pkgs.cacert}/etc/ssl/certs/ca-bundle.crt"
    ];
  };
}
```

Build and load the image directly into Podman:

```bash
nix build .#my-api-image
podman load < ./result
podman run --rm my-api:v1.4.0
```

## Firewall and DNS with `netavark`

When `virtualisation.podman.defaultNetwork.settings.dns_enabled = true` is set, Podman runs `aardvark-dns` on port 53 of the `podman0` bridge (and custom `podman network` bridges). If NixOS's `networking.nftables` firewall is active, allow DNS and container-to-container traffic on the Podman bridge:

```nix
{ ... }:
{
  networking.firewall.interfaces."podman+".allowedUDPPorts = [ 53 ];
  networking.firewall.interfaces."podman+".allowedTCPPorts = [ 53 ];
}
```

## Operational verification

```bash
# Inspect declarative container systemd units and logs
systemctl status podman-meilisearch.service
journalctl -u podman-meilisearch.service -n 50 --no-pager

# Check running containers, health status, and port bindings
sudo podman ps --format "table {{.Names}}\t{{.Status}}\t{{.Ports}}"

# Verify network configuration and aardvark-dns
sudo podman network inspect podman

# Check rootless user namespace mappings
podman unshare cat /proc/self/uid_map
```

## Failure-mode analysis

1. **Unpinned `:latest` tags breaking immutability**: Using `image = "redis:latest"` means `nixos-rebuild switch` does not guarantee reproducible behavior across machines or rollbacks. Always pin `@sha256:` digests.
2. **Rootless services dying on SSH logout**: Without `users.users.<name>.linger = true`, systemd terminates the user's `systemd --user` instance and all rootless containers as soon as their interactive session closes.
3. **Firewall blocking container DNS (`aardvark-dns`)**: Symptoms include containers failing to resolve sibling container names (`dial tcp: lookup db: i/o timeout`) while external IPs work. Opening UDP/TCP 53 on `podman+` resolves this immediately.
4. **Disk exhaustion from orphaned OCI layers**: Pulling updated image digests leaves old layers in `/var/lib/containers/storage`. Enable `virtualisation.podman.autoPrune.enable = true` (or `virtualisation.docker.autoPrune.enable = true`) to reclaim space on a schedule.

For running full NixOS systemd environments instead of OCI images, see [NixOS containers](08-nixos-containers.md). For fronting OCI services with TLS, see [TLS and reverse-proxy front door](06-tls-front-door.md), and for provisioning `environmentFiles` securely, see [sops-nix](02-sops-nix.md) and [firewall discipline](05-firewall-discipline.md).

## Declarative container services and data ownership

Treat each long-running container as a service with explicit image version, ports, environment, persistence, and restart behavior. NixOS can generate systemd units for OCI workloads, which makes service ordering and logs visible through the host manager. Persist application state outside the replaceable container layer, back it up with an application-aware method, and keep secrets out of the Nix store because evaluated configuration and store paths are world-readable. For a small host, compare the container approach with a native NixOS service module: native modules avoid image and container-runtime overhead, while OCI images can simplify applications whose upstream packaging is container-first. Example: [containerized services with NixOS](https://bkiran.com/blog/deploying-containers-nixos).

Additional references: [Rootless Podman with Home Manager](https://discourse.nixos.org/t/rootless-podman-setup-with-home-manager/57905).
