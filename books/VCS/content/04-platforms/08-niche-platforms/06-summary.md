---
title: Summary of Niche Platforms
---
# Summary of Niche Platforms

Self-hosted and specialized Git platforms span a wide spectrum from single-binary Go servers to multi-service enterprise appliances. Choosing among them requires matching operational capacity, review workflow expectations, and compliance requirements against each platform's architecture.

## Platform Comparison Matrix

| Platform | Runtime & Stack | Storage & HA Model | Code Review Paradigm | Built-in CI/CD & Packages | Primary Best Fit |
| :--- | :--- | :--- | :--- | :--- | :--- |
| [Codeberg](01-codeberg.md) | Forgejo (Go, hosted non-profit) | Managed by Codeberg e.V. | Pull Requests (GitHub-like) | Forgejo Actions, package registries | Public FOSS projects rejecting proprietary SaaS |
| [GitBucket](02-gitbucket.md) | JVM / Scala (WAR or standalone JAR) | Single node; H2 or external SQL | Pull Requests | Plugin-based (Jenkins/webhook integrations) | JVM-centric shops needing a drop-in servlet forge |
| [Gogs](03-gogs.md) | Go single binary | Single node; SQLite/PostgreSQL/MySQL | Minimal Pull Requests | Webhooks only (no native runner engine) | Ultra-lightweight embedded or homelab Git hosting |
| [Phorge and Arcanist](04-phorge-and-arcanist.md) | PHP + MySQL + `phd` daemons | Single node or clustered DB/storage | Differential (pre-commit / stacked diffs) | Harbormaster build plans | Teams committed to stacked-diff, pre-commit review |
| [GitHub Enterprise Server](05-github-enterprise-server.md) | Curated Linux VM appliance | Spokes (DGit), active/passive HA, cluster | Pull Requests | GitHub Actions (external runners), Packages | Regulated enterprises needing full GitHub parity on-prem |

## Architectural Trade-offs

### Operational Footprint vs. Feature Completeness

Single-binary and servlet forges ([Gogs](03-gogs.md) and [GitBucket](02-gitbucket.md)) minimize deployment complexity: one process, one database, and a filesystem directory for bare repositories. That simplicity trades away native CI runner orchestration, distributed Git storage, and enterprise identity governance (SCIM, EMU, hardware-key enforcement). Conversely, [GitHub Enterprise Server](05-github-enterprise-server.md) delivers complete feature parity with GitHub.com at the cost of dedicated VM resources, external object storage for Actions, and strict appliance lifecycle management.

### Review Workflow Lock-In

Most platforms standardize on branch-based Pull Requests, making repository migration straightforward: `git clone --mirror` moves all refs and history, leaving only issues and PR metadata to translate via API. [Phorge and Arcanist](04-phorge-and-arcanist.md) breaks that symmetry. Differential's stacked-diff model, `arc diff` metadata, and commit-message `Differential Revision:` trailers bind developer habits and CI triggers tightly to Conduit APIs.

> [!TIP]
> Before migrating into or out of a niche platform, audit repositories for platform-coupled artifacts—CI definitions, LFS pointers, submodules, and custom hooks—so you separate pure Git history from forge-specific automation.

## Pre-Migration Repository Audit

The script below inspects a local Git repository for platform-coupled files and configuration references before moving between forges.

```python
#!/usr/bin/env python3
"""Audit a Git repository for platform-specific coupling before forge migration."""

import pathlib
import subprocess
import sys

PLATFORM_MARKERS = {
    ".github/workflows": "GitHub Actions workflows",
    ".github/CODEOWNERS": "GitHub CODEOWNERS",
    ".forgejo/workflows": "Forgejo Actions workflows",
    ".gitea/workflows": "Gitea Actions workflows",
    ".arcconfig": "Arcanist / Phorge configuration",
    ".arclint": "Arcanist linter rules",
    ".gitmodules": "Git submodules (check relative vs absolute URLs)",
    ".gitattributes": "Git attributes (check filter=lfs)",
}


def audit_repo(repo_path: pathlib.Path) -> int:
    if not (repo_path / ".git").exists():
        print(f"Error: {repo_path} is not a Git working tree", file=sys.stderr)
        return 1

    print(f"Auditing {repo_path.resolve()}...\n")
    findings = 0

    for rel_path, description in PLATFORM_MARKERS.items():
        target = repo_path / rel_path
        if target.exists():
            print(f"[FOUND] {rel_path:<24} -> {description}")
            findings += 1

    lfs = subprocess.run(
        ["git", "-C", str(repo_path), "lfs", "ls-files"],
        capture_output=True,
        text=True,
        check=False,
    )
    if lfs.returncode == 0 and lfs.stdout.strip():
        count = len(lfs.stdout.strip().splitlines())
        print(f"[FOUND] Git LFS objects          -> {count} tracked file(s)")
        findings += 1

    if findings == 0:
        print("No platform-specific coupling markers detected.")
    return 0


if __name__ == "__main__":
    target_dir = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(".")
    sys.exit(audit_repo(target_dir))
```

## Common Selection Failure Modes

- **Underestimating Plugin and Fork Maintenance**: Choosing a niche forge for a single third-party plugin often fails when upstream APIs change and the plugin maintainer disappears. Verify recent release cadence and plugin compatibility before committing.
- **Conflating Backup with High Availability**: Running Gogs or GitBucket on a single VM with nightly filesystem backups protects against disk loss, not node failure. If an outage blocks every developer from pushing, active/passive or multi-node replication is required.
- **Ignoring Identity and Offboarding**: Deploying a lightweight forge with local username/password accounts creates orphaned credentials when staff leave. For any multi-team deployment, prioritize platforms with OIDC/SAML and automated deprovisioning.
