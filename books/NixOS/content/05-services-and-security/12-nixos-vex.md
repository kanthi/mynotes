---
title: 'nixos-vex: configuration-aware VEX for vulnerability triage'
---

# nixos-vex: configuration-aware VEX for vulnerability triage

Conventional vulnerability scanners match package names and upstream version numbers against NVD or OSV advisories. On NixOS, that naive matching generates massive false-positive noise: a scanner flags an `openssl` CVE even when Nixpkgs backported the fix, flags a `linux` kernel driver CVE when `CONFIG_X` is disabled, or flags a `cups` vulnerability on a headless server where `services.printing.enable` is `false`. **Vulnerability Exploitability eXchange (VEX)** solves this by publishing machine-readable assertions that state whether a vulnerability is actually exploitable in a specific product configuration.

## Why NixOS enables configuration-aware VEX

On imperative distributions, proving that a vulnerable library is unused or a kernel option is disabled requires inspecting mutable runtime files (`/etc/ssh/sshd_config`, `/boot/config-*`, `/etc/systemd/system`). On NixOS, the entire host is a pure function of `nixosConfigurations.<host>.config`:

- **Build-time vs. runtime separation**: Compilers, headers, and test frameworks live in `nativeBuildInputs` or `dev` outputs and never enter the runtime closure (`system.build.toplevel`).
- **Nixpkgs CVE backports**: Maintainers regularly cherry-pick upstream security patches into `patches = [ ./CVE-2025-XXXX.patch ]` without bumping the package `version` attribute.
- **Compile-time feature flags**: Derivations expose `configureFlags`, `mesonFlags`, and `boot.kernelPatches` / `structuredExtraConfig` directly in the evaluation graph.
- **Runtime reachability**: `config.services.*`, `config.networking.firewall`, and `config.systemd.services.*.serviceConfig` declare exactly which daemons are enabled, which ports are open, and which sandboxing primitives (`PrivateNetwork`, `DynamicUser`, `SystemCallFilter`) constrain each process.

`nixos-vex` (and equivalent Nix-evaluated VEX pipelines) reads these configuration facts directly from the flake evaluation and emits standardized **OpenVEX** (`application/vnd.openvex+json`) or **CycloneDX VEX** documents alongside the host SBOM.

## OpenVEX status and justification taxonomy

Every VEX statement links a vulnerability ID (CVE/GHSA), a product/component PURL, a status, and—when `not_affected`—a mandatory machine-readable justification:

| Status | Justification | NixOS evidence source |
| :--- | :--- | :--- |
| `fixed` | — | Derivation `patches` contains the CVE identifier or patched upstream commit |
| `not_affected` | `component_not_present` | Package exists only in `drv` build inputs, absent from `nix path-info -r` runtime closure |
| `not_affected` | `vulnerable_code_not_present` | Feature disabled at compile time (`--without-foo` or `CONFIG_FOO = no` in kernel config) |
| `not_affected` | `vulnerable_code_not_in_execute_path` | Service disabled (`services.<name>.enable = false`) or binary never invoked by any enabled unit |
| `not_affected` | `inline_mitigations_already_exist` | Exploitable vector blocked by `networking.firewall`, `PrivateNetwork = true`, or `sysctl` hardening |
| `affected` | — | Component is in runtime closure, unpatched, and reachable; requires remediation |

> [!IMPORTANT]
> Never emit `inline_mitigations_already_exist` solely because a firewall blocks external traffic if local untrusted users or compromised sibling containers can reach the socket on `127.0.0.1` or a Unix domain socket. Reserve that justification for cases where the specific attack vector is provably unreachable.

## Extracting patch and configuration evidence

You can inspect Nixpkgs patch metadata and host configuration state directly with `nix eval` before generating VEX statements.

### Checking whether a derivation includes a CVE patch

```bash
# Inspect patch filenames attached to a package in the pinned nixpkgs input
nix eval --json .#nixosConfigurations.prod-web.pkgs.openssl.patches \
  --apply 'ps: map (p: baseNameOf (toString p)) ps'
```

### Querying kernel and service reachability facts

```bash
# Check whether a specific systemd service is enabled on the host
nix eval --json .#nixosConfigurations.prod-web.config.systemd.services.cups.enable

# Check firewall exposure for a service port
nix eval --json .#nixosConfigurations.prod-web.config.networking.firewall.allowedTCPPorts
```

## Generating and applying an OpenVEX document

A minimal OpenVEX document emitted from a NixOS CI pipeline pairs the exact store path PURL (`pkg:nix/...`) with the evaluated justification:

```json
{
  "@context": "https://openvex.dev/ns/v0.2.0",
  "@id": "https://internal.example/vex/prod-web-2026-12-03.json",
  "author": "platform-security@internal.example",
  "timestamp": "2026-12-03T15:00:00Z",
  "version": 1,
  "statements": [
    {
      "vulnerability": {
        "name": "CVE-2025-12345"
      },
      "products": [
        {
          "@id": "pkg:nix/nixos-prod-web@25.11",
          "subcomponents": [
            {
              "@id": "pkg:generic/openssl@3.0.15"
            }
          ]
        }
      ],
      "status": "fixed",
      "action_statement": "Patched via nixpkgs derivation patch CVE-2025-12345.patch"
    },
    {
      "vulnerability": {
        "name": "CVE-2025-98765"
      },
      "products": [
        {
          "@id": "pkg:nix/nixos-prod-web@25.11",
          "subcomponents": [
            {
              "@id": "pkg:generic/libxml2@2.13.5"
            }
          ]
        }
      ],
      "status": "not_affected",
      "justification": "vulnerable_code_not_in_execute_path",
      "impact_statement": "Only linked by offline documentation tools; no network-facing unit enabled."
    }
  ]
}
```

### Applying VEX during CI vulnerability scans

Pass the generated OpenVEX file directly to `trivy` or `grype` alongside the host's CycloneDX SBOM so suppressed CVEs remain auditable in scan reports rather than silently deleted:

```bash
# Scan host CycloneDX SBOM with Trivy and overlay OpenVEX triage
trivy sbom ./prod-web.cdx.json \
  --vex ./prod-web.openvex.json \
  --severity HIGH,CRITICAL \
  --exit-code 1

# Or with Grype
grype sbom:./prod-web.cdx.json \
  --vex ./prod-web.openvex.json \
  --fail-on high
```

> [!TIP]
> Always store the `.cdx.json` SBOM and `.openvex.json` document together as immutable CI artifacts tied to the exact `toplevel` `/nix/store` hash. If an auditor asks why `CVE-2025-12345` did not block a release, both the scanner input and the Nix-derived proof are preserved.

## Failure modes in configuration-aware VEX

- **Stale VEX across `flake.lock` bumps**: Reusing an old VEX file after updating `nixpkgs` can falsely suppress a newly introduced regression. Always regenerate VEX on every flake evaluation that produces a new `toplevel` hash.
- **Unmapped patch names**: Some Nixpkgs updates pull in an upstream bugfix commit (`0001-fix-bounds-check.patch`) without mentioning the CVE ID in the filename. Relying solely on filename regexes misses these fixes; check `meta.knownVulnerabilities` or commit trailers when automating `fixed` statements.
- **Over-broad wildcard products**: Writing VEX statements against `pkg:generic/openssl` without scoping to the specific host closure (`pkg:nix/nixos-prod-web@...`) suppresses the CVE across unrelated container images or developer shells where the mitigation does not apply.

Related chapters: [Vulnerability Inventory across Profiles and Images](13-vuln-inventory-across-profiles.md) covers generating closure-exact SBOMs across hosts and images, and [Service hardening](04-hardening.md) covers the `systemd` sandboxing primitives used as inline mitigations.
