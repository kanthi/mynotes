---
title: The Future of Code Hosting
---

# The Future of Code Hosting

Code hosting platforms have evolved from passive Git-over-SSH servers into programmable software supply-chain control planes. Modern forges no longer just store commits and render diffs; they orchestrate speculative merge queues, mint ephemeral OIDC credentials for deployments, store cryptographic build attestations alongside source code, and increasingly support federated or peer-to-peer collaboration outside single-vendor silos.

## Stacked Changes and Speculative Merge Queues

Traditional pull-request workflows encourage large, monolithic branches because managing dependent branches (`feat-part-1` -> `feat-part-2` -> `feat-part-3`) manually in Git requires tedious cascading rebases. At the same time, high-throughput repositories suffer from **semantic merge conflicts**: two PRs pass CI independently against `main`, yet break the build when merged together.

Modern hosting architectures address both problems:

- **Native stacked-change awareness**: Platforms and companion tools (Gerrit's topic/relation chains, Graphite, GitLab stacked diffs, and `jj` bookmark stacks) track parent-child relationships between PRs so rebasing the base PR automatically restacks downstream PRs.
- **Speculative batched merge queues**: Instead of testing PRs one by one against `main`, a merge queue speculatively constructs a chain (`main + PR1`, `main + PR1 + PR2`, `main + PR1 + PR2 + PR3`) and runs CI in parallel. If `PR2` fails, the queue evicts `PR2` and re-runs `PR3` against `PR1` without stalling the rest of the queue.

```yaml
# Example GitHub ruleset / merge-queue policy concept (declarative config)
merge_queue:
  merge_method: SQUASH
  min_entries_to_merge: 1
  max_entries_to_merge: 5
  grouping_strategy: ALLGREEN
  check_response_timeout_minutes: 30
  status_checks_to_wait_for:
    - ci/unit-tests
    - ci/integration-smoke
```

## Cryptographic Provenance and Secretless CI

Static SSH deploy keys and long-lived personal access tokens (PATs) are being replaced by **short-lived OIDC federation** and **keyless cryptographic signing**.

### Ephemeral OIDC Runners

Instead of storing cloud provider credentials (`AWS_SECRET_ACCESS_KEY`) in forge secrets, CI runners request a signed JWT from the forge's OIDC provider scoped to the exact repository, branch, and environment (`repo:org/app:ref:refs/heads/main`). Cloud IAM (AWS, GCP, Azure) exchanges that token for temporary credentials lasting minutes.

### Sigstore and Keyless Commit/Artifact Signing

Managing GPG keyrings across hundreds of engineers does not scale. Modern workflows use SSH commit signing (`gpg.format = ssh`) or **Sigstore `gitsign`**, which binds an ephemeral signing certificate to the developer's corporate OIDC identity and records the signature timestamp in an immutable transparency log (Rekor):

```bash
# Configure Git to sign commits using Sigstore keyless OIDC (gitsign)
git config --local gpg.format x509
git config --local gpg.x509.program gitsign
git config --local commit.gpgsign true

# Verify a commit signature against the transparency log
git verify-commit HEAD
```

Forges increasingly store SLSA provenance attestations and SBOMs as OCI artifacts or Git-attached refs (`refs/notes/attestations`), allowing downstream consumers to verify that a binary was built from a specific reviewed commit on a trusted runner.

## Federation and Decentralized Hosting

Centralized SaaS forges introduce single-vendor lock-in and availability risks. Two alternative models are gaining production traction in 2025–2026:

- **Federated Forges (Forgejo / ForgeFed)**: Built on ActivityPub, ForgeFed enables a developer with an account on `forge-a.org` to open an issue or submit a pull request to a repository hosted on `forge-b.org` without creating a new account on every host.
- **Peer-to-Peer Code Collaboration (Radicle)**: Radicle replicates Git repositories and social metadata (issues, patches, reviews) as cryptographically signed Git objects (`refs/rad/*`) over a peer-to-peer gossip network, eliminating any central server dependency while keeping standard Git compatibility.

## Ephemeral Cloud Development Environments (CDEs)

Code hosting is tightening its coupling to cloud workspaces. Rather than cloning a multi-gigabyte repository onto a laptop and spending 45 minutes compiling dependencies, developers click a branch or PR link on the forge to attach to a pre-warmed container or VM snapshot indexed to the exact `main` commit. Because builds and caches are pre-computed per commit in CI, switching between five PR reviews takes seconds rather than polluting local working trees.

## Failure Modes

- **Merge queue starvation without bisection**: A single flaky integration test in a 5-PR speculative batch causes the entire batch to fail and requeue repeatedly, halting deployments. Configure automatic batch splitting/bisection and quarantine flaky tests out of the required merge-queue gate.
- **Keyless signature verification failures in air-gapped environments**: `gitsign` verification queries public Rekor transparency logs and Fulcio root certificates over HTTPS. Air-gapped or strictly firewalled runners must mirror the Fulcio/Rekor trust roots locally or use hardware-backed SSH/GPG keys instead.
- **Proprietary stack metadata lock-in**: Relying on third-party SaaS stacking tools that store parent-child PR relationships in external databases leaves your branch graph orphaned if you switch forges. Prefer workflows where stack topology is derivable directly from Git commit ancestry or standardized trailers.
- **Over-permissive OIDC trust policies**: Writing an IAM trust condition that trusts `repo:org/*` without restricting `ref:refs/heads/main` or `environment:production` allows any feature branch PR (or forked PR if misconfigured) to assume production deployment roles. Always pin OIDC subject claims to protected branches or deployment-approved environments.
