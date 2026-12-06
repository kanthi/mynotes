---
title: History and Philosophy
---

# History and Philosophy

GitLab began in 2011 as an open-source Ruby on Rails web interface wrapping Gitolite, built by Dmitriy Zaporozhets and Valery Sizov to give teams a self-hosted alternative to GitHub. Over the next fifteen years, it evolved from a repository browser into a full DevSecOps platform, shaped by three enduring commitments: an open-core single codebase, integrated CI/CD as a first-class primitive, and an engineering culture documented publicly in its company handbook.

## From Gitolite Wrapper to Single-Application SDLC

GitLab's architectural history is a series of replacements for external dependencies that failed to scale:

1. **2011–2013 (Gitolite to `gitlab-shell`):** Early GitLab delegated SSH key management and repository access control to Gitolite. Synchronizing Rails permissions with Gitolite configuration files proved fragile, so GitLab replaced Gitolite with `gitlab-shell`, querying the Rails internal API directly on every SSH push or pull.
2. **2014–2015 (Open-Core Split and Integrated CI):** GitLab Inc. formalized the split between Community Edition (CE) and Enterprise Edition (EE), and in 2015 merged **GitLab CI** directly into the core Rails application. Instead of maintaining a separate CI server integrated via webhooks, `.gitlab-ci.yml` became a native repository file evaluated inside the same transaction as a commit or merge request.
3. **2017–2020 (NFS to Gitaly):** As GitLab.com grew, serving bare Git repositories over shared NFS mounts caused severe latency spikes and outages. GitLab built **Gitaly**, a Go gRPC service running locally on storage nodes to own Git execution, later adding **Praefect** (and Raft-based Gitaly Cluster) for high availability without shared filesystems.
4. **2021–2026 (Database Decomposition, OCI Registry, and Cells):** To scale beyond a single PostgreSQL primary and support isolated multi-tenant SaaS deployments, GitLab decomposed its database into `main`, `ci`, and `sec` schemas, rewrote its Container Registry around a PostgreSQL metadata database for online garbage collection, and began rolling out the **Cells** architecture for horizontal SaaS sharding.

## The Open-Core Business Model

GitLab operates a single unified Git repository where open-source MIT-licensed code and proprietary Enterprise Edition code coexist. Proprietary features live under a dedicated `ee/` directory; stripping `ee/` produces GitLab Community Edition (CE).

This model creates a distinct operational dynamic:

- **Single binary/package upgrade path:** Organizations running CE or the free tier of EE run the exact same Omnibus package or Helm chart as Ultimate customers. Upgrading to a paid tier requires applying a license key rather than migrating platforms.
- **Buyer-based tiering:** GitLab prices features based on who cares about them. Individual contributor workflows (Git, basic CI/CD, merge requests, basic container registry) are free; team coordination features (multiple approvers, merge trains, scoped labels) sit in **Premium**; executive, security, and compliance workflows (SAST/DAST dashboards, compliance frameworks, audit streaming) sit in **Ultimate**.

> [!NOTE]
> If you self-host without a paid license, installing the Enterprise Edition (`gitlab-ee`) package in free mode is functionally identical to `gitlab-ce` and avoids a package migration if you ever purchase a license later.

## Convention Over Configuration and Auto DevOps

Inherited from Ruby on Rails, GitLab's product philosophy favors **convention over configuration**. Rather than requiring teams to wire together plugins for every repository:

- Dropping a `.gitlab-ci.yml` file at the root of a repository activates CI/CD automatically.
- Merge Requests (MRs)—GitLab's term for pull requests—are designed as the central unit of collaboration, integrating diff review, pipeline status, review apps (ephemeral per-branch environments), security diff reports, and approval gates in one view.
- **Auto DevOps** attempts to detect a repository's language, build a container image, run tests and security scans, and deploy to Kubernetes with zero manual pipeline authoring—though in production, most mature teams replace Auto DevOps with explicit, versioned CI/CD components.

## Evolution Through 2025–2026

Recent GitLab engineering reflects the realities of large-scale enterprise DevSecOps and AI-assisted development:

- **CI/CD Catalog and Components:** Replacing copy-pasted YAML `include:` snippets with versioned, reusable CI/CD components published to an internal or public catalog.
- **Pull-Based Kubernetes GitOps:** Deprecating legacy certificate-based cluster integrations in favor of the GitLab Agent for Kubernetes (`agentk` + KAS), which initiates outbound gRPC connections from inside private clusters and integrates natively with Flux.
- **Supply-Chain Security (SLSA/SBOM):** Native CycloneDX SBOM generation, SLSA provenance attestation, and dependency firewalling directly in the pipeline.
- **AI Integration (GitLab Duo):** Contextual code suggestions, merge request summaries, root-cause analysis on failed CI jobs, and vulnerability explanations wired into the existing permission boundary so private code stays scoped to authorized tenants.
