---
title: A Decision Framework
---

# A Decision Framework

Selecting a version control topology, client toolset, and hosting platform is an architectural commitment that shapes build times, CI/CD throughput, and developer onboarding for years. Rather than adopting tools by trend, evaluate your codebase and organization along measurable operational dimensions: repository byte size, commit rate, binary asset ratio, compliance requirements, and toolchain integration.

## Evaluating the Three Core Axes

Every VCS architecture decision decomposes into three orthogonal choices:

1. **Repository Topology**: Monorepo vs. polyrepo vs. modular multi-repo.
2. **Client & Storage Engine**: Standard Git vs. Scalar/partial-clone Git vs. Jujutsu (`jj`) colocated vs. Sapling/Perforce for multi-terabyte binary depots.
3. **Hosting & Governance Model**: Managed SaaS forge vs. self-hosted forge (GitLab, Forgejo, Gerrit) vs. federated/P2P models.

### Topology Selection Matrix

| Criterion | Monorepo | Polyrepo | Modular Hybrid |
| :--- | :--- | :--- | :--- |
| **Atomic cross-service refactors** | Native (single commit) | Requires coordinated PRs + versioning | Atomic within domain repos |
| **Build & test caching** | Mandatory (Bazel, Buck2, Turborepo) | Optional (standard per-repo CI) | Domain-scoped caching |
| **Access control granularity** | Coarse (branch/CODEOWNERS, not read-ACL) | Fine-grained per-repo RBAC | Fine-grained per domain |
| **Onboarding clone latency** | High without partial clone / sparse checkout | Low (clone only what you touch) | Low-to-moderate |
| **Release cadence coupling** | Shared trunk; requires feature flags | Independent per service | Independent per domain |

> [!IMPORTANT]
> Git does not support per-directory read permissions inside a single repository. If regulatory compliance or contractor isolation requires hiding `services/fraud-detection/` from engineers working on `services/web/`, you must place it in a separate repository (polyrepo or modular hybrid).

## Automated Repository Sizing and Recommendation

Before committing to a VCS migration or monorepo consolidation, measure the concrete metrics of your existing repositories. The following Python script inspects a local Git clone and recommends a concrete configuration tier based on object count, pack size, reference count, and largest blob size:

```python
#!/usr/bin/env python3
"""Assess a Git repository's scale metrics and recommend an operating tier."""
import subprocess
import sys


def git_output(*args: str, repo: str = ".") -> str:
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


def main() -> None:
    repo = sys.argv[1] if len(sys.argv) > 1 else "."

    counts = {}
    for line in git_output("count-objects", "-v", repo=repo).splitlines():
        key, val = line.split(":", 1)
        counts[key.strip()] = int(val.strip()) if val.strip().isdigit() else val.strip()

    pack_kb = counts.get("size-pack", 0) + counts.get("size", 0)
    ref_count = len(git_output("for-each-ref", "--format=%(refname)", repo=repo).splitlines())

    # Find largest blob in history
    rev_list = subprocess.Popen(
        ["git", "-C", repo, "rev-list", "--objects", "--all"],
        stdout=subprocess.PIPE,
        text=True,
    )
    cat_file = subprocess.check_output(
        ["git", "-C", repo, "cat-file", "--batch-check=%(objecttype) %(objectsize)"],
        stdin=rev_list.stdout,
        text=True,
    )
    rev_list.wait()

    max_blob_bytes = 0
    for line in cat_file.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0] == "blob":
            max_blob_bytes = max(max_blob_bytes, int(parts[1]))

    print(f"Pack/Loose Size : {pack_kb / 1024:.1f} MiB")
    print(f"Total Refs      : {ref_count}")
    print(f"Largest Blob    : {max_blob_bytes / (1024 * 1024):.2f} MiB")
    print("\nRecommendations:")

    if max_blob_bytes > 50 * 1024 * 1024:
        print("- [CRITICAL] Blobs > 50 MiB detected: adopt Git LFS or purge with git-filter-repo.")
    if pack_kb > 2 * 1024 * 1024:
        print("- [SCALE] Repo > 2 GiB: enable Scalar, partial clone (--filter=blob:none), and sparse-checkout.")
    else:
        print("- [OK] Standard full clone is appropriate.")
    if ref_count > 10_000:
        print("- [REFS] > 10,000 refs: prune stale CI/PR refs and evaluate Git reftable backend.")


if __name__ == "__main__":
    main()
```

Run this against your primary repositories to replace guesswork with empirical thresholds:

```bash
python3 assess_repo.py /path/to/repo
```

## Choosing a Client and Workflow Stack

Match client tooling to developer friction points rather than adopting complexity preemptively:

- **Standard Git (`git` 2.45+)**: Best default for polyrepos and small-to-medium monorepos (< 2 GiB, < 50,000 files). Zero onboarding overhead and universal IDE/CI support.
- **Git + Scalar + Cone-Mode Sparse Checkout**: Required once a repository exceeds ~2 GiB or 100,000 files, where `git status` and full clones degrade developer velocity.
- **Jujutsu (`jj`) in Colocated Mode**: Strong fit for teams practicing stacked pull requests, frequent rebasing, or parallel AI-agent edits where Git's staging index and mid-rebase conflict halts create friction—while keeping 100% compatibility with existing Git remotes and CI.
- **Perforce (`p4`) or Sapling + EdenFS**: Justified for game studios, CAD/media pipelines, or multi-terabyte monorepos with hundreds of gigabytes of uncompressible binary assets where Git LFS locking and packfile delta compression break down.

## Hosting Platform Trade-Offs

| Dimension | Managed SaaS (GitHub / GitLab Cloud) | Self-Hosted Enterprise (GitLab / Gitea / Forgejo) | Gerrit / Patch-Queue Centric |
| :--- | :--- | :--- | :--- |
| **Operational overhead** | Minimal (vendor-managed HA/backups) | High (upgrades, runner scaling, storage HA) | Moderate-to-high |
| **Data residency & air-gap** | Limited to vendor regions | Full control (VPC, on-prem, air-gapped) | Full control |
| **Stacked-change ergonomics** | Requires external tools or merge queues | Improving, similar to SaaS | Native per-commit review |
| **Ecosystem integrations** | Richest marketplace (OIDC, Dependabot, apps) | Good (GitLab) to basic (Forgejo) | Specialized |

## Failure Modes

- **Adopting a monorepo without hermetic build caching**: Consolidating 40 microservices into one repository without incremental build/test tooling (such as Bazel or affected-target CI graphs) causes every pull request to run the entire test suite, multiplying CI cost and queue wait times.
- **Choosing niche clients that break security and IDE tooling**: Mandating a non-Git client without colocated Git compatibility breaks IDE blame gutters, local pre-commit hooks, and SAST/secret scanners that shell out to `git diff`.
- **Ignoring merge-queue serialization limits**: On high-velocity trunk-based repositories (> 200 merges/day), naive linear merge queues become a mathematical bottleneck if CI takes 20 minutes per run. Pair trunk-based development with batched speculative merge queues or modular repo boundaries before hitting that ceiling.
- **Over-indexing on hosting features over data portability**: Storing deployment logic, issue workflows, and review approvals exclusively in proprietary forge APIs without periodic exports creates high switching costs if pricing, compliance, or outage patterns force a migration later.
