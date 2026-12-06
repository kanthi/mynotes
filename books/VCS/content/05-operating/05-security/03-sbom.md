---
title: SBOM
---

# SBOM

A Software Bill of Materials (SBOM) is a formal, machine-readable inventory of every component, library, license, cryptographic hash, and dependency relationship inside a software artifact. When a zero-day vulnerability like Log4Shell or a compromised library release emerges, an accurate SBOM lets security and platform teams answer "where is this package running?" in seconds via index queries instead of re-cloning and rebuilding hundreds of repositories.

## SBOM Formats: CycloneDX vs. SPDX

Two open standards dominate production SBOM tooling in 2025–2026:

| Dimension | CycloneDX (1.5 / 1.6) | SPDX (2.3 / 3.0) |
| :--- | :--- | :--- |
| **Origin & Stewardship** | OWASP | Linux Foundation (ISO/IEC 5962) |
| **Primary Strength** | Application security, vulnerability linkage, VEX/VDR, SaaS/AI BOMs | License compliance, legal provenance, broad build-system metadata |
| **Serializations** | JSON, XML, Protobuf | JSON, YAML, RDF/XML, Tag-Value |
| **Vulnerability Support** | Native `vulnerabilities` and VEX fields in the same schema | Supported via SPDX 3.0 Security profile or external VEX |
| **Tooling Ecosystem** | `cdxgen`, `syft`, `trivy`, Dependency-Track | `syft`, `trivy`, Yocto, Bazel, GitHub Dependency Graph |

Most vulnerability ingestion platforms (OWASP Dependency-Track, Grype, Trivy, Chainguard, Guac) accept both CycloneDX JSON and SPDX JSON. Pick one organization-wide standard—CycloneDX 1.6 JSON for security-first workflows or SPDX 2.3/3.0 JSON for license-heavy and federal compliance workflows—and enforce it across CI templates.

## Package URLs (`purl`) as Universal Identifiers

Component names alone are ambiguous across ecosystems (`requests` in PyPI vs npm, or Debian's `openssl` vs Alpine's `openssl`). Both CycloneDX and SPDX rely on **Package URL (`purl`)** strings to identify components unambiguously:

```text
pkg:golang/github.com/gin-gonic/gin@v1.10.0
pkg:npm/%40babel/core@7.26.0
pkg:pypi/cryptography@44.0.1
pkg:deb/debian/openssl@3.0.15-1~deb12u1?arch=amd64
pkg:oci/app-server@sha256:8f9c2b...?repository_url=ghcr.io/org/app-server
```

Every `purl` encodes the ecosystem type, namespace, package name, exact version, and optional qualifiers (`arch`, `distro`). Scanners match SBOM entries against OSV and NVD feeds using these `purl` identifiers.

## Generating SBOMs from Artifacts, Not Just Source

Generating an SBOM solely from `go.mod` or `requirements.txt` misses components introduced during compilation and packaging: OS base image libraries (`glibc`, `ca-certificates`), statically linked C dependencies, and tools installed in `Dockerfile` `RUN` steps.

Always generate the primary SBOM against the **final built artifact** (container image, binary, or archive) using tools like Anchore `syft` or `cdxgen`:

```bash
# Generate a CycloneDX JSON SBOM from a built container image
syft ghcr.io/org/service:v1.4.2 -o cyclonedx-json=sbom.cdx.json

# Generate an SPDX JSON SBOM from a compiled Go binary (reads embedded buildinfo)
syft ./dist/service-linux-amd64 -o spdx-json=sbom.spdx.json

# Scan the generated SBOM for vulnerabilities without re-fetching the image
grype sbom:./sbom.cdx.json
```

For compiled Go and Rust binaries, ensure build metadata is preserved (`-buildvcs=true` in Go, `cargo-auditable` in Rust) so SBOM generators can extract exact dependency versions directly from the binary's embedded metadata.

## Signing and Attesting SBOMs to OCI Registries

An unsigned `sbom.json` uploaded as a CI build artifact can be tampered with or detached from the binary it describes. Bind the SBOM cryptographically to the artifact's immutable SHA-256 digest as an OCI attestation using `cosign` and Sigstore keyless signing:

```bash
# Build and push image, capturing the immutable digest
IMAGE_DIGEST=$(docker buildx build --push -t ghcr.io/org/service:1.4.2 --iidfile /dev/stdout .)

# Generate CycloneDX SBOM for the exact pushed digest
syft "ghcr.io/org/service@${IMAGE_DIGEST}" -o cyclonedx-json=sbom.cdx.json

# Sign and attach the SBOM as an in-toto attestation in the OCI registry
cosign attest \
  --predicate sbom.cdx.json \
  --type cyclonedx \
  "ghcr.io/org/service@${IMAGE_DIGEST}"
```

Downstream admission controllers (Kyverno, Sigstore Policy Controller) can then verify that every container image deployed to Kubernetes has a valid, signed SBOM attestation from your CI OIDC identity:

```bash
cosign verify-attestation \
  --type cyclonedx \
  --certificate-identity-regexp="https://github.com/org/repo/.github/workflows/release.yml@.*" \
  --certificate-oidc-issuer="https://token.actions.githubusercontent.com" \
  "ghcr.io/org/service@${IMAGE_DIGEST}"
```

## VEX: Separating Inventory from Exploitability

An SBOM is a static snapshot of *what is present* at build time; it never changes unless the artifact is rebuilt. Vulnerability status, however, changes daily. **VEX (Vulnerability Exploitability eXchange)** is a companion machine-readable document (such as OpenVEX or CycloneDX VEX) that states whether a specific CVE in an SBOM is actually exploitable in that artifact.

VEX status justifications let security teams suppress false-positive alerts cleanly without editing the SBOM itself:

- `not_affected` (with justification such as `vulnerable_code_not_in_execute_path` or `inline_mitigations_already_exist`)
- `affected`
- `fixed`
- `under_investigation`

Example OpenVEX statement generated with `vexctl`:

```json
{
  "@context": "https://openvex.dev/ns/v0.2.0",
  "@id": "https://example.org/vex/2026-04-01",
  "author": "Platform Security <sec@example.org>",
  "timestamp": "2026-04-01T10:00:00Z",
  "version": 1,
  "statements": [
    {
      "vulnerability": { "name": "CVE-2025-12345" },
      "products": [
        { "@id": "pkg:oci/service@sha256:8f9c2b..." }
      ],
      "status": "not_affected",
      "justification": "vulnerable_code_not_in_execute_path",
      "impact_statement": "HTTP/3 QUIC listener is disabled at compile time."
    }
  ]
}
```

## Failure Modes and Pitfalls

- **Storing SBOMs only in CI logs or ephemeral artifacts**: If SBOMs expire after 90 days in GitHub Actions artifacts, you lose visibility into long-running production workloads. Push SBOMs to an OCI registry via `cosign attest` or ingest them into a central SBOM store (Dependency-Track, GUAC).
- **Tag-based instead of digest-based binding**: Attaching an SBOM to `:latest` or `:v1.4` breaks the link if a tag is overwritten. Always bind SBOMs to `sha256:...` digests.
- **Missing stripped or statically linked C/C++ libraries**: Compiling C/C++ binaries without package manager metadata leaves SBOM generators blind to vendored `zlib`, `openssl`, or `curl` copies. Use build-system SBOM plugins (CMake, Bazel, Yocto) or source-level SBOM merging alongside `syft`.
- **Mixing VEX into the SBOM file**: Modifying an SBOM file after release invalidates its cryptographic signature and digest binding. Keep the SBOM immutable and publish VEX updates as separate signed documents.
