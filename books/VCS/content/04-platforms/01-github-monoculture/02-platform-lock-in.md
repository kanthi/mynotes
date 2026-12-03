---
title: Risks of Platform Lock-in
---

# Risks of Platform Lock-in

Git's core data model—content-addressed blobs, trees, commits, and mutable refs—is an open standard that any compliant client or server can replicate with `git clone --mirror`. A modern Git hosting platform, however, is not a passive file server. It wraps that portable object database in proprietary relational metadata, identity bindings, automation runtimes, and package registries. When an engineering organization treats those surrounding layers as indistinguishable from Git itself, migrating off the platform shifts from a DNS cutover to a multi-quarter re-architecture.

## The Portability Boundary: Git vs. Forge State

Every repository hosted on a platform splits into two distinct durability tiers:

| Layer | Examples | Portability | Extraction Mechanism |
| :--- | :--- | :--- | :--- |
| **Git Core** | Commits, trees, blobs, tags, branch refs | Native | `git clone --mirror`, `git bundle` |
| **Git Extensions** | Git LFS pointers and binary objects | High | `git lfs fetch --all` |
| **Collaboration Metadata** | Pull requests, review threads, issues, labels, milestones | Low | Proprietary REST/GraphQL export |
| **Policy & Access Control** | Branch rulesets, `CODEOWNERS` enforcement, org teams, SCIM | None | Manual re-implementation |
| **Automation & Provenance** | CI/CD YAML DSLs, marketplace actions, OIDC trust, SLSA attestations | None | Workflow rewrite |
| **Artifact & Package Feeds** | Container registries (OCI), npm/PyPI/Maven feeds, release assets | Medium | Registry sync (`skopeo`, `oras`) |

> [!WARNING]
> Standard `git clone` does not fetch pull request refs (`refs/pull/*/head` or `refs/merge-requests/*/head`), LFS history beyond the current checkout, or any issue/review comments. Relying on developer workstations as an implicit backup leaves all non-branch state behind.

## Four Vectors of Technical Lock-in

### 1. CI/CD DSLs and Marketplace Coupling

CI/CD pipelines are typically the deepest source of lock-in. Platforms incentivize tight coupling by offering zero-config marketplace actions or reusable templates that encapsulate authentication, caching, and artifact uploads.

- **Proprietary expression syntax**: Context objects (`${{ github.event.pull_request.number }}`), matrix strategies, and reusable workflow callers do not translate 1:1 to GitLab CI, Woodpecker, or Buildkite.
- **Opaque third-party actions**: A workflow step like `uses: vendor/deploy-action@v4` executes arbitrary JavaScript or Docker containers wired to platform-specific environment variables (`GITHUB_OUTPUT`, `GITHUB_ENV`, `ACTIONS_ID_TOKEN_REQUEST_URL`).
- **Ephemeral runner assumptions**: Pipelines that depend on pre-installed toolchains on vendor-managed VM images fail silently when moved to self-hosted containers or bare-metal runners.

### 2. Identity, Authorization, and OIDC Federation

Modern cloud deployments replace static secrets with OpenID Connect (OIDC) federation. While OIDC is an open standard, trust policies in AWS IAM, GCP Workload Identity, and Azure Entra ID bind directly to the forge's issuer URL and claim schema:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Federated": "arn:aws:iam::123456789012:oidc-provider/token.actions.githubusercontent.com"
      },
      "Action": "sts:AssumeRoleWithWebIdentity",
      "Condition": {
        "StringLike": {
          "token.actions.githubusercontent.com:sub": "repo:acme-corp/payments:*"
        }
      }
    }
  ]
}
```

Moving that repository to another forge breaks production deployments unless cloud IAM trust policies, SAML/SCIM group mappings, and Sigstore/SLSA provenance verifiers are updated in lockstep.

### 3. Artifact Registries and Hardcoded Coordinates

Package lockfiles (`package-lock.json`, `Cargo.lock`, `go.sum`), container `FROM` lines, and Helm charts frequently embed platform-specific registry hostnames (`ghcr.io`, `registry.gitlab.com`, `npm.pkg.github.com`). Even when the underlying artifact format is standard OCI or tarball, rewriting thousands of immutable references across historical release tags invalidates checksums and breaks reproducible builds.

### 4. Collaboration History and Audit Trails

In regulated environments (SOC 2, ISO 27001, PCI-DSS), pull request approvals, reviewer identities, and CI check-run statuses form the legal audit trail for production changes. Because platforms store PRs in relational databases rather than Git notes or commit trailers, losing access to the original forge severs the link between a commit SHA and *who* approved it.

## Economic and Operational Lock-in

Beyond code and metadata, platforms exert commercial leverage once an organization's workflows depend on them:

- **Per-seat bundling**: Security scanners, secret scanning, merge queues, and SAML SSO are frequently gated behind enterprise tiers, multiplying per-developer costs as headcount grows.
- **Metered runner and storage overages**: Hosted CI minutes, Git LFS bandwidth, and artifact retention fees scale nonlinearly with monorepo size and test-suite duration.
- **API rate-limiting during exit**: Exporting tens of thousands of issues, PR comments, and release assets through REST or GraphQL APIs hits strict per-hour rate limits, turning an emergency exit into a days-long throttled batch job.

## Auditing Lock-in Surface Area

Before planning a migration or multi-forge strategy, quantify how deeply a repository depends on platform-specific primitives. The following Python script scans a local Git repository for workflow coupling, third-party action references, hardcoded platform domains, and LFS usage:

```python
#!/usr/bin/env python3
"""Audit a local repository for GitHub/forge lock-in surface area."""

import os
import re
import subprocess
from pathlib import Path

WORKFLOW_DIR = Path(".github/workflows")
PLATFORM_DOMAINS = re.compile(
    r"(github\.com|ghcr\.io|githubusercontent\.com|gitlab\.com|bitbucket\.org)"
)
USES_PATTERN = re.compile(r"^\s*-?\s*uses:\s*([^\s#]+)", re.MULTILINE)


def count_lfs_objects() -> int:
    try:
        out = subprocess.check_output(
            ["git", "lfs", "ls-files"], stderr=subprocess.DEVNULL, text=True
        )
        return len([line for line in out.splitlines() if line.strip()])
    except (subprocess.CalledProcessError, FileNotFoundError):
        return 0


def audit_repo() -> None:
    workflows = list(WORKFLOW_DIR.glob("*.y*ml")) if WORKFLOW_DIR.exists() else []
    actions: set[str] = set()
    for wf in workflows:
        actions.update(USES_PATTERN.findall(wf.read_text(errors="ignore")))

    domain_hits = 0
    for root, dirs, files in os.walk("."):
        dirs[:] = [d for d in dirs if d != ".git"]
        for fname in files:
            fpath = Path(root) / fname
            try:
                text = fpath.read_text(errors="ignore")
            except OSError:
                continue
            domain_hits += len(PLATFORM_DOMAINS.findall(text))

    print(f"Workflow files (.github/workflows): {len(workflows)}")
    print(f"Unique 'uses:' action references:   {len(actions)}")
    print(f"Hardcoded forge domain references:  {domain_hits}")
    print(f"Tracked Git LFS files:              {count_lfs_objects()}")


if __name__ == "__main__":
    audit_repo()
```

## Failure Modes During Unplanned Exits

Organizations that defer portability engineering until a billing dispute, outage, or policy change experience predictable failure modes:

1. **Silent CI/CD rot**: Migrated repositories still build locally, but release pipelines fail on missing secrets, incompatible runner OS images, or unimplemented matrix/concurrency keywords.
2. **Broken submodule and dependency URLs**: Relative submodules (`../lib.git`) survive migration, whereas absolute HTTPS/SSH URLs pointing to the old forge fail in air-gapped or decommissioned environments.
3. **Orphaned PR context**: Developers run `git blame` on a critical line, find a commit message like `Merge pull request #4821`, and have no way to read the architectural rationale recorded in the old platform's PR discussion.

## Designing for Low Switching Costs

- **Keep CI logic in repository scripts**: Have the CI YAML invoke `./scripts/ci-test.sh`, `Makefile` targets, or containerized tools (such as Dagger or Nix) so the YAML file remains a 20-line trigger shim.
- **Record rationale in commit messages and trailers**: Require meaningful commit bodies and `Reviewed-by:` / `Co-authored-by:` trailers rather than relying solely on web UI PR descriptions.
- **Use custom domains for registries and pages**: Serve container images and internal packages behind an organization-controlled CNAME or reverse proxy (`registry.example.com`) rather than raw vendor domains.
- **Automate continuous metadata backups**: Schedule periodic exports of issues, PRs, and wikis alongside `git clone --mirror` so exit readiness is continuously tested.

> [!TIP]
> Treating your primary Git forge as a replaceable collaboration layer—while keeping build logic, dependency coordinates, and architectural decisions inside the Git tree itself—reduces platform migration from an existential project to a routine infrastructure change.
