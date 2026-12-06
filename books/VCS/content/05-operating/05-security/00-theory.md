---
title: Theory
---

# Theory: Supply Chain is Trust in What You Did Not Write

Modern software repositories contain a small fraction of first-party code and a large graph of third-party dependencies, build toolchains, CI/CD actions, and container base images. Version control systems verify the integrity of objects stored inside the Git directed acyclic graph (DAG), yet they do not verify whether an author's account was compromised, whether a dependency's maintainer changed, or whether a compiled binary matches the committed source tree. Supply chain security is the discipline of bounding, verifying, and auditing every implicit trust relationship across that lifecycle.

## What Git Verifies and What It Does Not

Git uses content-addressable storage (SHA-1 or SHA-256). Every blob, tree, commit, and annotated tag is hashed, and each commit hashes the IDs of its root tree and parent commits. Once an object is in the DAG, mutating a single byte changes its object ID and breaks every descendant hash.

That cryptographic chain proves **structural integrity after object creation**, not **authenticity or provenance**:

- **Forged identity fields**: `author` and `committer` headers are arbitrary strings controlled by the client (`git commit --author="Alice <alice@example.com>"`). Unless commits are cryptographically signed and verified against a trusted identity registry on the server, Git accepts any name and email.
- **Unverified external inputs**: Git does not inspect package lockfiles, container digests, or CI workflow definitions for malicious payloads.
- **Source-to-artifact gap**: A clean Git tree does not guarantee that the published artifact was built from that tree without tampering during compilation, packaging, or upload.

```text
+-------------------+     +-------------------+     +-------------------+
|   Workstation     |     |    VCS Forge      |     |   CI/CD Runner    |
| - Unsigned code?  | --> | - AuthN / AuthZ   | --> | - Untrusted PRs?  |
| - Leaked secrets? |     | - Branch rulesets |     | - Token scope?    |
| - Compromised IDE |     | - Pre-receive     |     | - Runner isolation|
+-------------------+     +-------------------+     +-------------------+
                                                              |
                                                              v
+-------------------+     +-------------------+     +-------------------+
| Production Runtime|     | Package Registry  |     | Build & Attest    |
| - Admission ctrl  | <-- | - Immutable tags? | <-- | - Reproducible?   |
| - SBOM / VEX      |     | - Provenance chk  |     | - SLSA / Sigstore |
+-------------------+     +-------------------+     +-------------------+
```

## Trust Boundaries Across the Delivery Pipeline

Every handoff between stages introduces a distinct trust boundary where a compromise in an earlier or lateral system can subvert production:

1. **Developer workstation**: Holds SSH keys, signing keys, personal access tokens (PATs), and local Git configuration. A compromised endpoint or malicious IDE extension can inject code into commits signed by the legitimate developer's key.
2. **Transport and VCS forge**: Enforces authentication, authorization, branch protection rulesets, and server-side hooks. A misconfigured webhook, over-privileged PAT, or missing ruleset allows direct pushes to protected branches or silent rule bypasses.
3. **Transitive dependency graph**: A single direct dependency routinely pulls in dozens or hundreds of transitive packages. Package managers (`npm`, `pip`, `cargo`, `go`) execute or link code you never reviewed, and several ecosystems execute arbitrary install scripts (`postinstall`, `setup.py`, `build.rs`) during dependency installation itself.
4. **CI/CD execution environment**: Runners hold deployment credentials, OIDC identities, and package-publishing tokens. If an untrusted pull request can trigger a workflow with access to repository secrets or persistent runner state, the attacker bypasses code review entirely.
5. **Artifact and container registries**: Store built outputs. Without cryptographic provenance linking an artifact digest back to a specific Git commit and CI workflow run, an attacker with registry write access can replace binaries without touching the Git repository.

## Provenance and Attestation Frameworks

To close the gap between source control and production artifacts, 2025–2026 production pipelines pair VCS controls with verifiable build provenance:

- **SLSA (Supply-chain Levels for Software Artifacts) v1.0+**: Defines progressive requirements for build isolation, non-falsifiable provenance metadata, and verified source history. At SLSA Build L2/L3, the build platform—not the developer or build script—generates and signs provenance stating which Git repository, commit SHA, and workflow produced a given artifact digest.
- **in-toto attestations**: A standard JSON envelope (`Statement` + `Predicate`) binding an artifact's cryptographic digest to structured metadata such as SLSA provenance, SBOMs, or vulnerability scan results.
- **Sigstore (Fulcio, Rekor, Cosign)**: Eliminates long-lived static signing keys in CI. A workload exchanges a short-lived OIDC token from the CI provider for an ephemeral X.509 certificate from Fulcio, signs the artifact or attestation, and records the signature timestamp in the Rekor transparency log.

> [!IMPORTANT]
> Provenance does not prove that code is bug-free or benign; it proves **where the bytes came from** and **which automated process built them**, making unauthorized substitution detectable before deployment.

## Failure Modes of Incomplete Supply Chain Controls

Organizations frequently adopt isolated point tools that leave critical gaps:

| Control Adopted | Remaining Exposure | Required Companion Control |
| :--- | :--- | :--- |
| Client-side commit signing | Developers bypass or lose keys; server accepts unsigned commits | Server-side `pre-receive` or forge ruleset enforcement ([Signed Commits on the Server](01-signed-commits-on-server.md)) |
| Dependency scanning on manifests only | Misses exact resolved transitive versions and hash mismatches | Scan lockfiles and compiled artifacts ([Dependency Scanning](02-dependency-scanning.md)) |
| Pre-commit secret scanning only | Bypassed with `git commit --no-verify` or web UI edits | Server-side push protection and CI history scanning ([Secrets Detection](04-secrets-detection.md)) |
| Generating SBOMs from source | Misses statically linked C libraries, OS packages, and build injections | Generate SBOMs from final build artifacts ([SBOM](03-sbom.md)) |
| Locking `main` branch only | Compromised CI runner or `pull_request_target` workflow steals deploy tokens | Harden CI permissions, runner isolation, and forge config ([Platform-Level Hardening](06-platform-hardening.md)) |

## How the Controls Fit Together

Securing a VCS platform requires layering controls so no single bypass compromises production:

1. **Identity and commit authenticity**: Bind every commit on protected branches to a verified identity via [Signed Commits on the Server](01-signed-commits-on-server.md).
2. **Code and credential hygiene**: Block leaked credentials before they enter shared history with [Secrets Detection](04-secrets-detection.md), and harden Git wrapper scripts against CLI parsing flaws covered in [Git argument injection and `--` / `--end-of-options`](07-git-argument-injection-end-of-options.md).
3. **Third-party visibility**: Track vulnerabilities and component inventories across lockfiles and artifacts with [Dependency Scanning](02-dependency-scanning.md) and [SBOM](03-sbom.md).
4. **Platform and pipeline defense**: Defend against active exploitation patterns described in [Supply Chain Attacks](05-supply-chain-attacks.md) through [Platform-Level Hardening](06-platform-hardening.md).
