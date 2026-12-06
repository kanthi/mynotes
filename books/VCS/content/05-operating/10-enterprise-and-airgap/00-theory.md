---
title: Theory
---

# Theory: Air-Gap is a Closed Universe of Bytes

An air-gapped environment is not merely a network without a default gateway—it is a **closed universe of bytes**. Every bit that executes, compiles, verifies, or authenticates inside the enclave must either originate inside the boundary or cross an explicit, auditable transfer gate. Designing a version control system for an air-gapped enclave requires reasoning from first principles about dependency closure, cryptographic trust without live CAs, and asymmetric state synchronization.

## The Dependency Closure Problem

Teams routinely underestimate what "hosting Git offline" entails. Mirroring a bare Git repository transfers only the commits, trees, and blobs tracked in that repository. Modern software builds, however, are not self-contained within a single Git DAG. A typical build pipeline pulls:

1. **Git submodules and LFS objects**: Separate repositories and out-of-band binary storage referenced only by pointer hashes.
2. **Language-ecosystem packages**: `go.mod` / `sum.golang.org` entries, `Cargo.lock` crates, `package-lock.json` tarballs, and Python wheels.
3. **Container and OS layers**: Base OCI images, `apt`/`apk`/`rpm` packages, and toolchain binaries.
4. **Dynamic CI actions**: Reusable workflow definitions (GitHub Actions, GitLab CI includes) referenced by URL or tag.

If any single node in this transitive dependency graph resolves against a public endpoint at build time, the pipeline fails inside the enclave. An air-gapped VCS platform therefore operates as the anchor of a complete **offline artifact graph**: every repository commit must correspond to a verifiable, locally hosted closure of all external inputs required to build and test it.

```text
External Universe                     Transfer Gate                    Closed Enclave
-----------------                     -------------                    --------------
Git Upstream   ──(git bundle)──────▶  [ Malware Scan ] ──▶ Internal Forge
OCI Registry   ──(tar / oras)──────▶  [ Hash Verify  ] ──▶ Internal Registry
Pkg Registries ──(vendor / proxy)──▶  [ Sig Check    ] ──▶ Offline Pkg Mirror
Time / CRLs    ──(signed snapshot)─▶  [ Audit Log    ] ──▶ Internal PKI / NTP
```

## Cryptographic Trust Without Live Connectivity

Public-key infrastructure on the open internet assumes continuous reachability for certificate transparency logs, OCSP responders, CRL distribution points, and timestamping authorities (TSAs). In a closed universe of bytes, external OCSP and CRL checks either hang until TCP timeout or fail closed, breaking `git clone` over HTTPS and container pulls.

Three invariants govern offline cryptographic verification:

- **Self-contained trust roots**: All TLS certificates, SSH host/user CA keys, and commit-signing roots must terminate at an internal Root CA provisioned inside the enclave.
- **Bundled verification proofs**: Artifact signatures (such as Sigstore Cosign bundles or GPG-signed tags) must carry offline-verifiable inclusion proofs and certificate chains rather than requiring live queries to public transparency logs like `rekor.sigstore.dev`.
- **Monotonic internal time**: Certificate validity windows (`NotBefore`, `NotAfter`) and token expirations depend on accurate wall-clock time. An air-gapped enclave requires an authoritative internal time source (GPS-disciplined NTP or hardware clock) so nodes agree on whether a certificate is valid.

> [!WARNING]
> Never disable TLS verification (`http.sslVerify = false`) inside an air-gapped network as a shortcut around internal CA distribution. Without TLS verification, any compromised host on the enclave LAN can intercept credentials and inject malicious objects during `git fetch`.

## Asymmetric State Synchronization

Because no live TCP connection bridges the air gap, synchronization between an external upstream and the internal forge is inherently **batch-oriented and asymmetric**:

- **Unidirectional transfer (data diode / optical isolation)**: Bytes flow only from low-side (external) to high-side (enclave). The external side never receives feedback about which commits the enclave already holds, so the exporter must track a conservative high-water mark (last exported ref state) and generate incremental `git bundle` archives.
- **Bidirectional transfer (sneakernet / controlled gateway)**: Changes can flow back out, introducing the possibility of **ref divergence**. If internal engineers patch a mirrored repository locally while upstream advances the same branch, automated fast-forward imports fail.

### Deterministic Boundary Representation

To cross a physical or optical gap safely, every transfer unit must be self-describing, content-addressed, and verifiable before ingestion:

- **Git history**: `git bundle` packs the exact reachable object graph between a set of basis commits and target refs into a single binary file that `git bundle verify` can validate against the target repository before updating any ref.
- **Manifests**: A signed JSON or text manifest listing SHA-256 digests of every bundle, LFS tarball, and OCI archive ensures that bit-rot or truncated copies during media transfer are caught before import.

## Failure Modes in Closed-Universe Design

- **Implicit internet assumptions in tooling**: Build tools and linters frequently phone home for version checks, telemetry, or schema downloads (for example, downloading a JSON schema from `schemastore.org`). Each hidden network call adds latency (waiting for DNS/TCP timeouts) or breaks builds outright.
- **LFS pointer-blob desynchronization**: Mirroring Git refs without concurrently transferring the referenced Git LFS objects leaves repositories in a broken state where `git checkout` fails on missing OIDs.
- **Certificate expiration cliff**: When an internal intermediate CA or CRL expires inside an air-gapped network, recovery is manual and slow because automated ACME/Let's Encrypt renewals cannot reach external validators.

For concrete implementation patterns—incremental bundling scripts, offline dependency mirroring, and internal PKI setup—proceed to [Air-Gapped Deployments](01-air-gapped.md). When the enclave must instead selectively bridge to cloud regions, see [Multi-Cloud and Hybrid](02-multi-cloud-hybrid.md).
