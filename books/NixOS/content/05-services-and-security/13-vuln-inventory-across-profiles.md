---
title: Vulnerability Inventory across Profiles and Images
---

# Vulnerability Inventory across Profiles and Images

Scanning `/nix/store` directly on a live NixOS host produces an inaccurate vulnerability inventory. Because `/nix/store` retains rolled-back system generations, build-time toolchains, and inactive user profiles until garbage collection runs, a naive filesystem scan attributes CVEs from dead or unreferenced store paths to production workloads. Accurate inventory on NixOS requires computing the **exact runtime closure** of each deployed profile, specialisation, or image artifact and converting that closure graph into a CycloneDX SBOM.

![Generating an exact runtime CycloneDX SBOM and vulnerability inventory from a NixOS closure](../../images/diagram-nixos-sbom-vuln-closure.svg)

## Runtime closure vs. build-time closure

Every NixOS host, specialisation, container image, or installer ISO has a root derivation output—such as `config.system.build.toplevel`, `config.system.build.isoImage`, or an `ociTools.buildImage` tarball.

- **Runtime closure** (`nix path-info -r /run/current-system`): Only the store paths referenced by the running system at execution time. Compilers (`gcc`), build tools (`cmake`, `meson`), and `-dev` header outputs are excluded unless explicitly referenced at runtime.
- **Deriver / build-time closure** (`nix-store -qR $(nix-store -qd /run/current-system)`): Includes every build dependency required to compile the system from source. Use this for supply-chain provenance and builder auditing, never for runtime CVE exposure scoring.

> [!IMPORTANT]
> Always target the evaluated `toplevel` or image output path when generating a runtime SBOM. Scanning `/nix/store` with generic container/filesystem scanners (`trivy fs /nix/store`) mixes active profiles with uncollected generations and build-only inputs.

## Generating CycloneDX SBOMs from closures

### Single-host and CI closure extraction

You can inspect a system's runtime closure directly from a flake without booting the target machine, or query `/run/current-system` on a live host:

```bash
# List all runtime store paths for a host configuration
nix path-info -r --json .#nixosConfigurations.prod-web.config.system.build.toplevel \
  > prod-web-closure.json

# Generate a CycloneDX SBOM from the runtime closure using sbomnix
nix run nixpkgs#sbomnix -- \
  --type runtime \
  --cdx prod-web.cdx.json \
  .#nixosConfigurations.prod-web.config.system.build.toplevel
```

For air-gapped or reproducible CI pipelines, `exportReferencesGraph` inside a Nix derivation captures the exact closure metadata (`pname`, `version`, store path, references) at evaluation/build time without requiring a post-build `nix path-info` call.

### Diffing closures across generations and profiles

Before promoting a `flake.lock` update from staging to production, diff the closures to see which packages changed versions and whether any new runtime dependencies were pulled in:

```bash
# Compare current staging system against production
nix store diff-closures \
  /nix/var/nix/profiles/system-41-link \
  /nix/var/nix/profiles/system-42-link
```

## Inventorying heterogeneous targets

Production fleets rarely consist of a single homogeneous NixOS profile. A typical platform maintains four distinct artifact classes, each requiring its own SBOM entry in the central inventory:

| Artifact class | Nix attribute / output | Scanner target | Notes |
| :--- | :--- | :--- | :--- |
| Bare-metal / VM host | `nixosConfigurations.<host>.config.system.build.toplevel` | Runtime closure (`sbomnix --type runtime`) | Excludes inactive generations and `dev` outputs |
| System specialisation | `config.specialisation.<name>.configuration.system.build.toplevel` | Separate runtime closure per specialisation | Emergency or maintenance modes may pull extra tools |
| OCI container image | `pkgs.dockerTools.buildLayeredImage` / `ociTools.buildImage` | `trivy image` on the tarball **or** closure SBOM | Both match, because container layers contain only the closure |
| Netboot / Installer ISO | `config.system.build.isoImage` / `netbootRamdisk` | Runtime closure of `isoImage` / `squashfs` | Often includes `parted`, `wpa_supplicant`, and firmware |

### Aggregating fleet-wide inventory in CI

A flake `checks` or CI matrix script can iterate over every `nixosConfigurations` attribute and OCI image output, emit one `.cdx.json` per target, and scan them against a pinned vulnerability database:

```bash
#!/usr/bin/env bash
set -euo pipefail

mkdir -p ./sboms ./reports

hosts=$(nix eval --json .#nixosConfigurations --apply builtins.attrNames | jq -r '.[]')

for host in $hosts; do
  toplevel=$(nix build --no-link --print-out-paths \
    ".#nixosConfigurations.${host}.config.system.build.toplevel")

  nix run nixpkgs#sbomnix -- \
    --type runtime \
    --cdx "./sboms/${host}.cdx.json" \
    "$toplevel"

  trivy sbom "./sboms/${host}.cdx.json" \
    --format json \
    --output "./reports/${host}.trivy.json"
done
```

## Centralizing and querying fleet exposure

Once every profile and image produces a CycloneDX SBOM, upload them to a central inventory store (such as OWASP Dependency-Track) tagged with `environment`, `host`, and the Git commit SHA of the flake:

1. **Instant blast-radius queries**: When a new CVE drops (e.g., in `xz`, `openssh`, or `glibc`), query the inventory by PURL or CPE to list every affected host profile, specialisation, and OCI image in seconds—without SSHing into nodes.
2. **Overlay VEX triage**: Attach host-specific OpenVEX documents (see [nixos-vex: configuration-aware VEX for vulnerability triage](12-nixos-vex.md)) so patched or unreachable CVEs are marked `fixed` or `not_affected` across the fleet.
3. **Policy gates**: Fail CI promotion if any production profile introduces an unmitigated `CRITICAL` CVE without an accompanying VEX justification or patch override.

> [!TIP]
> Pin the vulnerability database (`trivy-db` or Grype DB) in CI or cache it per pipeline run when comparing two commits. Otherwise, a database update mid-run makes it look like a harmless NixOS module change introduced new CVEs.

## Common inventory pitfalls

- **CPE/PURL mismatches on Nixpkgs forks**: Custom internal derivations with non-standard `pname` values (e.g., `my-openssl-fips`) will not match NVD CPEs unless `meta.cpe` or explicit PURLs are set in the derivation.
- **Uncollected `/nix/store` confusion**: Running `vulnix --system` checks `/run/current-system`, whereas `vulnix /nix/store` scans every leftover store path on disk. Always pass the active profile link or `--system`.
- **Missing kernel and firmware visibility**: Ensure your SBOM generator includes `config.boot.kernelPackages.kernel` and `hardware.firmware` (`linux-firmware`) store paths, as scanners that only parse ELF binaries miss kernel and microcode CVEs.

Related chapters: [nixos-vex: configuration-aware VEX for vulnerability triage](12-nixos-vex.md) covers suppressing false positives with Nix-derived proof, and [Store, profiles, and garbage collection](../02-nix-on-linux/03-store-profiles-and-gc.md) explains how generations and GC roots govern `/nix/store` retention.
