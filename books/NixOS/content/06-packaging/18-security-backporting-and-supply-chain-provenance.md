---
title: Security Backporting, Vulnerability Triage, and Supply Chain Provenance
---

# Security Backporting, Vulnerability Triage, and Supply Chain Provenance

Securing a Nix-built fleet requires aligning vulnerability scanners, patching workflows, and cryptographic provenance with how Nix actually builds and links software. Conventional Linux distribution tools assume `/usr/lib` package databases and mutable `/etc` state; Nix gives you an exact, immutable dependency graph—provided you scan runtime closures accurately, backport without breaking ABIs, and close the trust gap between source commits and signed binary cache NARs.

## Vulnerability Triage in Nix Closures

Generic container scanners (`trivy`, `grype`) often misreport NixOS images because they either miss `/nix/store` packages lacking `/var/lib/dpkg` metadata or scan `.drv` build inputs and report build-time-only tools (`cmake`, `gcc`, `autoconf`) as runtime vulnerabilities.

Start triage from the **runtime closure** (`nix path-info -r`) rather than the build-time derivation graph:

```bash
# List every store path reachable at runtime for a NixOS system or package:
nix path-info -r /run/current-system
```

For Nix-native CVE scanning against the National Vulnerability Database (NVD) or OSV:

- **`vulnix`**: Inspects `.drv` metadata (`pname`, `version`, `patches`) across a runtime closure and applies a whitelist TOML file for false positives or mitigated CVEs.
- **SBOM-driven scanning (`sbomnix` / `bombon`)**: Generates a CycloneDX or SPDX SBOM from the Nix derivation graph (including Rust `Cargo.lock`, Go `go.mod`, and Python dependencies), which standard scanners like `grype` or Dependency-Track can ingest directly.

### Separating Reachable Risk from False Positives

Before rushing a patch, classify the finding across three dimensions:

1. **Output isolation**: Check whether the vulnerable store path is only in a `dev` or `doc` output ([Multiple Outputs](06-multiple-outputs.md)) that is absent from the production closure.
2. **Runtime reachability**: Use `nix why-depends /run/current-system /nix/store/<vulnerable-path>` to trace the exact reference chain keeping the package in the closure.
3. **Configuration and platform applicability**: Verify whether the vulnerable feature is compiled in (`configureFlags`, `cmakeFlags`) or reachable on your target OS/architecture.

## Surgical CVE Backporting vs Version Bumps

When a real vulnerability affects production, choose between two remediation paths:

- **Version bump**: Appropriate for leaf applications (`curl` CLI, `nginx`, internal services) or when upstream guarantees ABI stability in a patch release (for example, `3.2.1` → `3.2.2`).
- **Surgical CVE backport (`fetchpatch`)**: Mandatory when bumping a core shared library (`openssl`, `glibc`, `zlib`, `libxml2`) would change its SONAME or ABI and force a massive rebuild across hundreds of packages.

Apply a surgical upstream commit with `fetchpatch` (always pinned with an explicit `hash`):

```nix
final: prev: {
  libxml2 = prev.libxml2.overrideAttrs (old: {
    patches = (old.patches or [ ]) ++ [
      (final.fetchpatch {
        name = "CVE-2025-XXXX.patch";
        url = "https://gitlab.gnome.org/GNOME/libxml2/-/commit/0123456789abcdef.patch";
        hash = "sha256-BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=";
      })
    ];
  });
}
```

### Emergency Hotfixes with `replaceRuntimeDependencies`

Rebuilding `openssl` or `glibc` in a global overlay forces every reverse dependency to recompile. In an emergency, `pkgs.replaceRuntimeDependencies` rewrites store path references in prebuilt binaries *without* recompiling their callers:

```nix
let
  patchedOpenssl = pkgs.openssl.overrideAttrs (old: {
    patches = (old.patches or [ ]) ++ [ ./cve-openssl-fix.patch ];
  });
in
{
  system.replaceRuntimeDependencies = [
    {
      original = pkgs.openssl;
      replacement = patchedOpenssl;
    }
  ];
}
```

> [!CAUTION]
> `replaceRuntimeDependencies` is strictly an emergency stopgap for **dynamically linked** libraries whose ABI, symbol versions, and struct layouts remain 100% identical. It **cannot** patch statically linked binaries (Go, Rust, Haskell, `pkgsStatic`), because the vulnerable code is compiled directly into the executable rather than loaded from a `.so` store path. For Go and Rust services, you must patch `vendorHash`/`cargoHash` or bump the dependency and rebuild the binary derivation.

## SBOM Generation and VEX Statements

A Nix derivation already contains exact provenance inputs: `src` URLs, FOD hashes, applied `patches`, `buildInputs`, and compiler versions. Generating an SPDX or CycloneDX SBOM directly from the derivation graph produces far higher fidelity than heuristic filesystem scanning:

```bash
# Example using sbomnix to generate a CycloneDX SBOM for a runtime closure
nix run github:tiiuae/sbomnix -- /run/current-system --cdx-out=system-sbom.cdx.json
```

When a scanner flags a CVE in your SBOM that does not affect your deployment—because you backported the patch, disabled the vulnerable feature at compile time, or blocked the attack vector via NixOS systemd sandboxing—publish a **VEX** (Vulnerability Exploitability eXchange) document alongside the SBOM rather than silently deleting entries from the SBOM.

| VEX Status | Meaning | Nix Example |
| :--- | :--- | :--- |
| **`fixed`** | Vulnerability patched in this store path | `fetchpatch` applied to `libxml2` while `version` string remains `2.12.7` |
| **`not_affected`** | Vulnerable code is absent or unreachable | Built with `-DENABLE_LEGACY_PROTO=OFF` or only present in `.dev` output |
| **`affected`** | Exploitable; mitigation or rebuild in progress | Tracked for next release window |

## Binary Cache Signing and Build Provenance

Ed25519 NAR signing (`nix store sign` and `trusted-public-keys` in `/etc/nix/nix.conf`) guarantees **transport authenticity**: a consumer host verifies that a NAR was signed by a trusted key before unpacking it into `/nix/store`. However, a NAR signature alone does *not* prove how the output was built—only that whoever holds the signing key endorsed those bytes.

Closing the source-to-binary trust gap requires combining three mechanisms:

1. **Isolated, ephemeral builders**: Generate and store the Ed25519 cache signing key only inside dedicated release builders (never on developer laptops or untrusted PR runners).
2. **SLSA provenance attestations**: Emit signed SLSA Provenance (in-toto JSON) in your release pipeline binding the exact `git` commit, `flake.lock` digest, `.drv` hash, and builder identity to the resulting NAR hashes.
3. **Reproducible rebuild verification**: Periodically verify critical closures on an independent builder using `nix build --check` ([Reproducibility](11-reproducibility.md)). If two independent builders produce bit-for-bit identical store paths from the same `.drv`, a compromised cache or single builder cannot inject silent backdoors without detection.

```bash
# Re-execute a build locally and compare byte-for-byte against the cached store path
nix build .#acme-agent --check --keep-failed
```

If `--check` detects a mismatch, Nix preserves the second build output alongside the cached one and reports the differing path so you can inspect it with `diffoscope`.
