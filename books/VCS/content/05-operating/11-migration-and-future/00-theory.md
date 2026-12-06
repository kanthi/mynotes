---
title: Theory
---

# Theory: Migration is Mapping Names, Then Objects, Then Metadata

Migrating between version control platforms—whether moving from Subversion or Perforce to Git, consolidating self-hosted GitLab/Bitbucket instances into GitHub, or transitioning toward next-generation DAG stores—fails when treated as a simple file copy. Every VCS migration is a strict three-phase transformation: **mapping names**, **mapping objects**, and **mapping metadata**. Executing these phases out of order breaks cryptographic links, orphans pull-request discussions, and corrupts audit trails.

```text
Phase 1: Names             Phase 2: Objects              Phase 3: Metadata
--------------             ----------------              -----------------
Identities (.mailmap)  ──▶ Commits, Trees, Blobs     ──▶ Pull / Merge Requests
Org / Repo Paths           LFS Pointers & Binaries       Inline Review Comments
Ref Namespaces             Optional History Rewrite      Issues, CI, Webhooks, Rules
```

## Phase 1: Mapping Names

Names are the addressing layer of a VCS. Before a single byte of history moves, three naming spaces must be deterministically mapped from source to target:

1. **Developer and bot identities**: Source commits carry `Author` and `Committer` strings (`Name <email>`), while the target forge maps users via SSO UIDs, primary emails, and service-account tokens. Normalize legacy or duplicate emails upfront using a `.mailmap` or identity-mapping table so historical contributions attribute cleanly to active accounts.
2. **Repository and namespace paths**: Bitbucket projects, GitLab nested subgroups (`org/platform/payments/api`), and flat GitHub organizations (`org/payments-api`) have incompatible hierarchy depths. Define a bijective slug mapping and HTTP/SSH redirect plan before creating target repositories.
3. **Reference namespaces**: Standard branches (`refs/heads/*`) and tags (`refs/tags/*`) map 1:1, but forge-specific refs—such as GitHub `refs/pull/*/head` or GitLab `refs/merge-requests/*/head`—must either be excluded from the raw Git mirror or rewritten into archival namespaces so they do not pollute active refs on the destination.

## Phase 2: Mapping Objects

Once names are fixed, transfer the content-addressed Directed Acyclic Graph (DAG) and its out-of-band binaries:

- **Zero-rewrite mirror (immutable SHAs)**: When moving Git-to-Git without altering history, every commit, tree, blob, and annotated tag keeps its exact SHA-1 (or SHA-256) object ID. Preserving object IDs is the strongest invariant possible: external release manifests, SBOMs, and signed tags remain cryptographically valid.
- **History-rewriting migration**: When purging leaked secrets, splitting a monorepo, or stripping oversized binaries via `git-filter-repo`, every descendant commit receives a new object ID. Record an explicit `old_sha -> new_sha` translation table during the rewrite; without it, Phase 3 metadata cannot resolve which commit a pull request or issue comment originally referenced.
- **LFS and object-format boundaries**: Transfer Git LFS objects alongside Git packfiles so pointer files resolve immediately on checkout. When migrating from legacy SHA-1 repositories to SHA-256 repositories, maintain bidirectional object-map tables (`git-fast-export` / `git-fast-import` or Git's interoperability object-format mapping).

> [!CAUTION]
> Never run `git filter-repo` or rewrite commit SHAs *after* importing pull requests and review comments into the target forge. Changing commit hashes invalidates diff anchors, closes open pull requests as "unrelated histories," and breaks blame links.

## Phase 3: Mapping Metadata

A Git repository stores snapshots of files; a code forge stores the collaborative state around those snapshots. Metadata is the hardest phase because there is no universal wire protocol for it:

- **Pull/Merge Requests and inline diffs**: Require valid source/target branch refs, matching commit SHAs, and mapped user IDs from Phases 1 and 2.
- **Issues, labels, and milestones**: Depend on user mappings and repository IDs, and often require rewriting cross-repository references (`org/old-repo#42` to `org/new-repo#42`) inside markdown bodies.
- **Governance and automation**: Branch protection rules, CODEOWNERS paths, deploy keys, webhooks, and CI pipeline definitions (`.gitlab-ci.yml` vs `.github/workflows/*.yml`) rarely translate 1:1 and must be verified against the target forge's permission model.

## Verification Invariants

A migration is complete only when automated checks prove equivalence across all three phases before lifting the write-freeze on the source platform:

1. **Ref and object parity**: Every non-internal branch and tag exists on the target with the exact expected commit OID (or mapped post-rewrite OID) and identical root tree hash (`git rev-parse <ref>^{tree}`).
2. **Checkout integrity**: `git fsck --full` passes with zero missing blobs or broken links, and `git lfs fetch --all` succeeds on a clean clone.
3. **Metadata completeness**: Total open/closed PR counts, issue counts, and branch-protection rules match the source inventory.

## Failure Modes in Migration Design

- **Rewriting history without preserving SHAs in commit messages**: Teams that rewrite commits lose references like `cherry-picked from abc1234` or `Reverts "foo" (def5678)`. Always preserve an audit mapping or annotate rewritten commits with original SHAs.
- **Migrating active repositories without a write-freeze**: Running a multi-hour metadata import while developers continue pushing to the source repository creates split-brain state. Put source repositories into read-only mode during the final incremental sync and cutover.
- **Neglecting downstream webhooks and CI consumers**: Moving repositories without updating CI triggers, Argo CD/Flux GitRepository URLs, and Terraform module sources causes silent deployment stalls after DNS cutover.

For concrete cutover playbooks and tooling, see [Migration Strategies](01-migration-strategies.md), [Preserving History](02-preserving-history.md), and [Interoperability](03-interoperability.md).
