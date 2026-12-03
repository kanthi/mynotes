---
title: When Gitea or Forgejo Fits
---

# When Gitea or Forgejo Fits

Choosing a Git forge is an operational and governance decision, not a feature-checklist race. Gitea and Forgejo occupy a distinct architectural niche: low-overhead, self-hosted Git collaboration with an integrated Actions engine and package registries, packaged in a single binary. Knowing both where they excel and where their single-binary model breaks down prevents costly mid-scale migrations.

## Where Gitea and Forgejo Excel

### Resource-Constrained and Edge Environments

A full GitLab Omnibus or Sourcegraph deployment requires 4–8 GB of RAM just to idle. Gitea and Forgejo idle under 150 MB of RAM and boot in under two seconds. They run comfortably on:
- Single-board computers, homelabs, and air-gapped field servers
- Small-to-medium engineering teams (5–500 developers) wanting self-hosted Git without a dedicated platform-engineering team
- CI/CD control planes where builds are offloaded to ephemeral `act_runner` or `forgejo-runner` workers

### Sovereign, Air-Gapped, and Compliance-Bound Hosting

Because there are no external SaaS license checks, telemetry callbacks (when disabled), or mandatory cloud dependencies, both platforms deploy cleanly into air-gapped networks, sovereign clouds, and defense/industrial environments. Package registries (Cargo, npm, OCI/Docker, PyPI, Go, Maven, NuGet) are built into the same binary, eliminating the need to maintain Nexus or Artifactory for modest artifact volumes.

### Familiar GitHub-Style Workflow Without SaaS Lock-In

Teams migrating off GitHub find an immediately familiar UI: pull requests, branch protection rules, `CODEOWNERS`, status checks, and YAML workflows (`.github/workflows/` compatibility). Unlike Gerrit or SourceHut, onboarding developers requires almost zero workflow retraining.

## Choosing Between Gitea and Forgejo

Once the lightweight self-hosted model fits, choosing between Gitea and Forgejo comes down to governance, licensing, and ecosystem trajectory (detailed in [The Forgejo Fork](02-forgejo-fork.md) and [Architecture Comparison](03-comparison.md)):

| Decision Factor | Prefer Forgejo | Prefer Gitea |
| :--- | :--- | :--- |
| **Governance & Licensing** | Non-profit stewardship (Codeberg e.V.), strict copyleft (GPLv3+ from v9+), zero proprietary enterprise tier | Venture-backed commercial entity (Gitea Ltd.), MIT-licensed core with commercial Enterprise features |
| **Federation & Open Standards** | Active development of ForgeFed / ActivityPub federation across instances | Focused on single-instance and commercial enterprise multi-org features |
| **Enterprise Support Contracts** | Community and third-party commercial support | Direct commercial SLA, enterprise support, and managed cloud (Gitea Cloud) |
| **Compatibility** | High API/config compatibility with Gitea 1.21, diverging intentionally on security defaults and UI/UX | Upstream baseline for many third-party Terraform providers and integrations |

> [!NOTE]
> Because Forgejo v1.19–v1.21 stayed drop-in compatible with Gitea before branching its own release numbering (Forgejo 7, 8, 9, 10+), migrating *from* Gitea to Forgejo is straightforward on older versions, but diverges increasingly on newer releases as database schemas and configuration keys evolve independently.

## Where Gitea and Forgejo Do Not Fit

### Multi-Region Active-Active Global Scale

If your organization has 5,000+ engineers distributed across continents requiring active-active geo-replicated Git read/write primaries, Gitea and Forgejo hit a wall. Bare Git repositories require POSIX filesystem locks, so you cannot trivially run active-active multi-region writers without building custom Git replication layers (something GitHub's Spokes or GitLab's Gitaly Cluster solve natively).

### Deeply Integrated Enterprise Portfolio Management

Gitea and Forgejo intentionally keep issue tracking lightweight (issues, labels, milestones, Kanban project boards). Organizations that require cross-team OKR rollups, complex Jira-style state machines, native SAST/DAST vulnerability dashboards, or compliance-audited release governance find GitLab Ultimate or GitHub Enterprise + Jira more complete.

### Patch-Stack and Monorepo-First Code Review

If your engineering culture relies on stacked diffs, per-commit review (`Change-Id` patchsets), or massive monorepos with thousands of daily commits into a single branch (such as Android/AOSP or Chromium), Gerrit's patchset model or Phabricator/Phorge handles rebasing and partial approvals far better than GitHub-style branch-based pull requests.

## Selection Checklist

Use this threshold test before committing to Gitea or Forgejo:

1. **Team size & concurrency**: Under ~1,000 active daily users on a single region? **Fits.**
2. **Operational budget**: Want to manage one binary + PostgreSQL + S3 rather than a 15-service Kubernetes chart? **Fits.**
3. **CI architecture**: Willing to manage external runner pools (`forgejo-runner` / `act_runner`) with proper container/VM isolation? **Fits.**
4. **Enterprise compliance**: Do you require SOC2-certified vendor SLAs, native security scanning UIs, or multi-region active-active Geo? **Re-evaluate GitLab, GitHub Enterprise, or Bitbucket Data Center.**

For organizations that pass checks 1–3, Gitea and Forgejo deliver 90% of GitHub's daily developer ergonomics at 5% of the infrastructure footprint.
