---
title: A Framework for This Part
---

# A Framework for This Part

Comparing Git hosting platforms by feature checklists alone leads to misleading conclusions: nearly every modern forge advertises "CI/CD, pull requests, issue tracking, and container registries." To evaluate platforms rigorously across the remainder of this part, each candidate is analyzed along five architectural and operational axes.

## The Five Evaluation Axes

### 1. Data and Storage Model

How the platform stores Git objects, refs, and surrounding metadata determines its scaling ceiling and backup story:

- **Git storage topology**: Direct POSIX filesystem access (simple, single-node) versus a dedicated Git RPC layer such as Gitaly (supports horizontal sharding and replication at the cost of network overhead).
- **Relational metadata**: Schema complexity and database engine requirements (PostgreSQL, MySQL, SQLite).
- **Large objects and artifacts**: Native S3/object-storage integration for Git LFS, CI logs, and package registries.

### 2. Review and Workflow Paradigm

A forge encodes an opinionated model of how code changes are proposed, reviewed, and integrated:

- **Branch-based Pull/Merge Requests**: Long-lived or feature branches merged via merge commits, squash, or rebase (GitHub, GitLab, Gitea/Forgejo, Bitbucket).
- **Commit-based Patch Sets**: Individual commits tracked across amendments via `Change-Id` trailers, enabling native stacked-diff workflows (Gerrit).
- **Patch-by-Email**: Plain-text patches (`git format-patch` / `git send-email`) reviewed on mailing lists without requiring a web account (SourceHut).

### 3. Identity, Authorization, and Compliance

Enterprise and regulated deployments depend on how identity and policy boundaries are enforced:

- **Authentication**: SSH keys, HTTPS tokens, OIDC/SAML SSO, and SCIM directory synchronization.
- **Authorization granularity**: Organization/team RBAC, per-branch protection rulesets, `CODEOWNERS` enforcement, and path-level restrictions.
- **Auditability**: Immutable audit logs for clone/push events, admin actions, and cryptographically signed commits.

### 4. Automation and Extensibility

Platforms differ sharply in how external tools and CI/CD pipelines integrate:

- **Native CI/CD**: Built-in runner orchestration versus external webhook-driven CI.
- **API surface**: REST, GraphQL, and gRPC completeness for automating repository provisioning and compliance checks.
- **Extensibility**: Webhooks, server-side Git hooks, marketplace plugins, or OAuth/App frameworks.

### 5. Operational and Licensing Footprint

Day-2 operations and commercial terms often outweigh feature differences:

- **Resource baseline**: Minimum RAM/CPU for idle operation, HA clustering complexity, and upgrade cadence.
- **Backup and Disaster Recovery**: Ability to achieve low RPO/RTO without downtime.
- **Licensing model**: True OSI-approved open source (MIT, AGPL, GPL, Apache-2.0) versus open-core or proprietary source-available tiers where SSO, HA, or security scanning require paid licenses.

## Quick-Reference Platform Selection Matrix

| Organization Profile | Primary Constraints | Recommended Candidates | Where to Read Next |
| :--- | :--- | :--- | :--- |
| **Homelab / Small Team (1–25 devs)** | Low RAM/CPU, fast setup, zero licensing fees | Forgejo, Gitea | [Gitea and Forgejo](../04-gitea-and-forgejo/00-theory.md) |
| **Integrated DevSecOps Org** | Single vendor for VCS, CI, registries, and security | GitLab | [GitLab](../03-gitlab/00-theory.md) |
| **Atlassian-Standardized Enterprise** | Tight Jira/Confluence/Crowd integration | Bitbucket | [Bitbucket](../05-bitbucket/00-theory.md) |
| **Large Monorepo / Linear History** | Stacked diffs, strict pre-merge CI gating, fine ACLs | Gerrit | [Gerrit](../06-gerrit/00-theory.md) |
| **Minimalist / Kernel-Style OSS** | Email patches, scriptable APIs, no heavy JS UI | SourceHut | [SourceHut](../07-sourcehut/00-theory.md) |
| **Specialized / Community Hosting** | Non-profit OSS hosting, JVM stack, or GHES parity | Codeberg, GitBucket, GHES | [Niche Platforms](../08-niche-platforms/00-theory.md) |

## Scoring Candidates Programmatically

When presenting a platform recommendation to stakeholders, encode requirements as explicit weights rather than ad-hoc preferences. The following Python script scores platform candidates against weighted operational criteria:

```python
#!/usr/bin/env python3
"""Weighted evaluation rubric for Git hosting platform selection."""

WEIGHTS = {
    "low_ops_footprint": 0.25,
    "integrated_ci_security": 0.20,
    "stacked_diff_review": 0.15,
    "enterprise_sso_audit": 0.20,
    "open_source_licensing": 0.20,
}

# Scores on a 1 (weak) to 5 (strong) scale per axis
PLATFORMS = {
    "Forgejo": {
        "low_ops_footprint": 5,
        "integrated_ci_security": 3,
        "stacked_diff_review": 2,
        "enterprise_sso_audit": 3,
        "open_source_licensing": 5,
    },
    "GitLab": {
        "low_ops_footprint": 2,
        "integrated_ci_security": 5,
        "stacked_diff_review": 2,
        "enterprise_sso_audit": 5,
        "open_source_licensing": 3,
    },
    "Gerrit": {
        "low_ops_footprint": 3,
        "integrated_ci_security": 2,
        "stacked_diff_review": 5,
        "enterprise_sso_audit": 4,
        "open_source_licensing": 5,
    },
    "SourceHut": {
        "low_ops_footprint": 4,
        "integrated_ci_security": 3,
        "stacked_diff_review": 4,
        "enterprise_sso_audit": 2,
        "open_source_licensing": 5,
    },
}


def rank_platforms() -> None:
    results = []
    for name, scores in PLATFORMS.items():
        total = sum(scores[k] * WEIGHTS[k] for k in WEIGHTS)
        results.append((total, name))
    for score, name in sorted(results, reverse=True):
        print(f"{name:<12} weighted_score={score:.2f}/5.00")


if __name__ == "__main__":
    rank_platforms()
```

> [!NOTE]
> Before evaluating specific products, the next section—[Platform Architecture](../02-platform-architecture/00-theory.md)—establishes how every Git forge is built internally from storage, metadata, identity, and job-execution primitives.
