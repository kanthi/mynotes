---
title: Native CI
---

# Native CI

Native CI platforms—GitHub Actions, GitLab CI/CD, and Forgejo Actions—embed the pipeline scheduler directly inside the VCS control plane. Eliminating external webhook plumbing unlocks three structural advantages: **unified RBAC**, **ephemeral per-job credentials**, and **native OpenID Connect (OIDC) federation** to cloud providers.

## Architectural Advantages Over External CI

1. **Zero-plumbing event binding**: Workflow files live in the repository (`.github/workflows/*.yml`, `.gitlab-ci.yml`) and version alongside the code they test. Branch protections and merge queues natively understand check-run identities without configuring external OAuth apps or webhook secrets.
2. **Per-job scoped tokens**: Instead of provisioning a shared bot PAT with broad org-wide write access, native CI mints a short-lived `GITHUB_TOKEN` or `CI_JOB_TOKEN` scoped to the exact repository and expired automatically when the job finishes.
3. **Environment protection gates**: Deployment jobs can target named environments (`staging`, `production`) guarded by manual approvers, wait timers, and branch/tag restrictions (`refs/tags/v*` only) enforced by the VCS server itself.

## Least-Privilege Token Scoping and OIDC Federation

By default in many older organizations, `GITHUB_TOKEN` was granted `read-write` permissions across repository contents, packages, and pull requests. In 2025–2026 production baselines:

- Set the organization/repository default workflow permission to **read-only** (`contents: read`).
- Explicitly declare `permissions: {}` (or `contents: read`) at the top level of every workflow file, elevating permissions **only on the specific job** that needs them (for example, `packages: write` or `id-token: write` in a release job).
- **Replace static cloud keys with OIDC**: Rather than storing long-lived `AWS_ACCESS_KEY_ID` or GCP JSON keys in CI secrets, request an OIDC JWT (`id-token: write`). The cloud IAM role verifies the JWT's `sub` claim (e.g., `repo:org/app:environment:production`) and issues 15-minute STS credentials.

## Runner Trust Boundaries

Native CI separates the **control plane** (hosted by GitHub/GitLab) from the **execution plane** (runners):

- **Platform-hosted ephemeral runners**: Provisioned fresh per job and destroyed immediately after completion. Safe for public repositories and untrusted fork PRs.
- **Self-hosted runners** (Actions Runner Controller on Kubernetes, GitLab Runner): Needed for private VPC access, custom GPUs, or large local caches.

> [!CAUTION]
> **Never** attach persistent, non-ephemeral self-hosted runners to public repositories or repositories that accept external fork PRs. Any user who opens a PR can execute arbitrary shell commands on the runner, steal cached credentials, pivot into your internal VPC, and poison future jobs running on the same host. If you must run self-hosted runners for untrusted code, isolate every job in a fresh microVM (Firecracker, Kata Containers) with zero persistent disk state and strict egress firewalling.

## Supply-Chain Hardening in Native Workflows

Native CI workflows are prime targets for software supply-chain attacks:

1. **Pin third-party actions by full SHA**: Mutable tags like `@v4` can be force-pushed upstream if an action maintainer's account is compromised. Always pin to the 40-character commit SHA with a version comment for Dependabot/Renovate updates.
2. **Prevent script injection**: Never interpolate untrusted PR metadata (`${{ github.event.pull_request.title }}`, `${{ github.head_ref }}`) directly inside a `run:` shell script—an attacker can name a branch `feat/$(curl ...)` and achieve shell injection. Pass untrusted values through `env:` variables and double-quote them (`"$PR_TITLE"`).
3. **Cache isolation**: Pull-request caches are isolated per branch, whereas caches created on `main` are readable by PRs. Never store secrets or signing keys in build caches, and avoid running privileged release steps using caches populated by untrusted branches.
4. **Provenance attestations**: Emit SLSA build provenance (`actions/attest-build-provenance`) from release workflows so downstream consumers and admission controllers can verify which commit and workflow produced an artifact.

## Runnable Example: Production-Hardened GitHub Actions Workflow

The workflow below demonstrates 2025–2026 best practices: top-level least privilege (`permissions: {}`), PR concurrency cancellation, SHA-pinned actions, safe `env:` variable passing, and OIDC-authenticated deployment gated by a `production` environment.

```yaml
# .github/workflows/ci-cd.yml
name: CI and Production Deploy

on:
  push:
    branches: [main]
  pull_request:
    branches: [main]

# Deny all permissions by default; grant per-job only what is required
permissions: {}

concurrency:
  group: ${{ github.workflow }}-${{ github.ref }}
  cancel-in-progress: ${{ github.event_name == 'pull_request' }}

jobs:
  test:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - name: Checkout repository
        uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2

      - name: Log PR metadata safely via env
        if: github.event_name == 'pull_request'
        env:
          PR_TITLE: ${{ github.event.pull_request.title }}
        run: |
          printf 'Testing PR: %s\n' "$PR_TITLE"

      - name: Run unit tests
        run: |
          echo "Running deterministic test suite..."

  deploy-production:
    needs: test
    if: github.event_name == 'push' && github.ref == 'refs/heads/main'
    runs-on: ubuntu-latest
    environment: production
    permissions:
      contents: read
      id-token: write # Required for OIDC federation; zero static AWS keys
    steps:
      - name: Checkout repository
        uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2

      - name: Assume AWS role via OIDC
        uses: aws-actions/configure-aws-credentials@e3dd6a429d7300a6a4c196c26e071d42e0343502 # v4.0.2
        with:
          role-to-assume: arn:aws:iam::123456789012:role/github-oidc-deploy
          aws-region: us-east-1

      - name: Deploy artifact
        run: |
          aws sts get-caller-identity
```

Notice how `concurrency.cancel-in-progress` evaluates to `true` only on `pull_request` events—never on `main` pushes—protecting `deploy-production` from mid-deploy cancellation.

## Common Failure Modes

- **Over-privileged `GITHUB_TOKEN` defaults**: Relying on legacy org defaults (`read-write`) means any compromised third-party action in a PR workflow can push commits or tamper with releases.
- **Unrestricted OIDC trust policies**: Configuring an AWS/GCP OIDC IAM trust policy with `"sub": "repo:org/*"` allows *any* branch or *any* repository in the organization—including an unreviewed feature branch—to assume the production deploy role. Always scope the OIDC `sub` claim to `repo:org/repo:environment:production` or `repo:org/repo:ref:refs/heads/main`.
- **Self-hosted runner lateral movement**: Reusing a persistent VM across jobs leaves `/tmp`, Docker sockets, and `~/.aws` or SSH agent sockets exposed from one build to the next.
