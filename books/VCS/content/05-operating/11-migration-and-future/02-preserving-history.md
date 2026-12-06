---
title: Preserving History
---

# Preserving History

In a content-addressed version control system, every commit ID is a cryptographic hash of its tree, parent commit IDs, author/committer metadata, and message. Changing any ancestor—even fixing a typo in a 10-year-old commit message or stripping a leaked API key—cascades forward and changes every downstream commit hash. Preserving history in production means deciding which parts of the DAG must remain bit-for-bit immutable, which parts require surgical rewriting, and how to maintain traceability across those boundaries.

## Content-Addressed Identity and Rewrite Blast Radius

Because commit hashes form a Merkle DAG:

- **Immutable preservation** keeps the exact commit OIDs (`SHA-1` or `SHA-256`), preserving GPG/SSH/Sigstore commit signatures, `git notes`, and external references in issue trackers or release manifests.
- **Topologically preserved rewrites** rewrite commit hashes (for example, extracting a directory or purging secrets) while keeping commit timestamps, authorship, parent-child relationships, and tag names intact.

> [!WARNING]
> Any operation that alters commit hashes invalidates cryptographic signatures on commits and annotated tags. Before rewriting a repository with signed releases, archive the original repository in read-only cold storage and re-sign only the newly generated tags if organizational policy permits.

## Surgical History Extraction with `git filter-repo`

`git filter-branch` is slow, error-prone, and officially deprecated, while BFG Repo-Cleaner lacks fine-grained path and callback controls. In modern Git operations, [`git-filter-repo`](https://github.com/newren/git-filter-repo) is the standard tool for splitting monorepos, merging histories, and purging sensitive files.

### Extracting a Subdirectory into a Standalone Repository

Suppose a team is spinning `services/billing` out of a monorepo while keeping full commit history for that service:

```bash
#!/usr/bin/env bash
set -euo pipefail

# Always run filter-repo on a fresh clone to protect your working copy
git clone --no-local /srv/git/monorepo.git billing-service
cd billing-service

# Extract only services/billing and move its contents to the repository root.
# --prune-empty=always drops commits that did not touch this path.
git filter-repo \
  --path services/billing/ \
  --path-rename services/billing/: \
  --prune-empty always \
  --tag-rename '':'billing-'
```

`--path-rename services/billing/:` promotes files under `services/billing/` to the new repository root so `git log --follow` and IDE blame views continue working without path prefixes. `--tag-rename '':'billing-'` prevents tag collisions if multiple services shared generic tags like `v1.0.0`.

### Merging Polyrepos into a Monorepo

When consolidating multiple repositories into a single monorepo without losing per-service history, rewrite each source repository into its target subdirectory first, then merge them as unrelated histories:

```bash
#!/usr/bin/env bash
set -euo pipefail

mkdir consolidated-monorepo && cd consolidated-monorepo
git init -b main
git commit --allow-empty -m "chore: initialize consolidated monorepo"

for svc in auth ledger; do
  git clone --no-local "../${svc}.git" "/tmp/${svc}-prep"
  git -C "/tmp/${svc}-prep" filter-repo --to-subdirectory-filter "services/${svc}"
  git remote add "$svc" "/tmp/${svc}-prep"
  git fetch "$svc"
  git merge --allow-unrelated-histories --no-edit "${svc}/main" \
    -m "chore: import ${svc} history into services/${svc}"
  git remote remove "$svc"
  rm -rf "/tmp/${svc}-prep"
done
```

Because each service's commits were rewritten into `services/<svc>/` prior to the merge, `git log -- services/auth` shows the complete, clean history of `auth` with zero file path conflicts during the merge.

## Normalizing Author Identities with `.mailmap`

Long-lived repositories accumulate inconsistent author names and defunct corporate email addresses. Rewriting commits just to fix author strings breaks every commit hash. Instead, commit a `.mailmap` file at the repository root. Git commands (`git shortlog`, `git log --use-mailmap`, `git blame`) resolve canonical identities at read time without mutating the DAG:

```text
# Canonical Name <canonical@example.com> Old Name <old@example.com>
Ada Lovelace <ada@example.org> <ada.lovelace@legacy-corp.local>
Ada Lovelace <ada@example.org> Ada L. <ada@university.edu>
Grace Hopper <grace@example.org> root <root@build-box-01>
```

Verify the mapping locally before committing `.mailmap`:

```bash
git shortlog -sn --all --use-mailmap
```

## Archiving Deep History with `git replace`

When a 15-year-old repository has grown to tens of gigabytes of legacy assets, teams often want a fast, shallow active repository without deleting historical accountability. `git replace --graft` lets you truncate the active repository at a chosen boundary commit while keeping the full history in a separate archive remote that developers can fetch on demand.

```bash
# 1. Create a shallow boundary commit on the active branch (parentless)
CUTOFF_SHA="$(git rev-parse v2023.01.0^{commit})"
NEW_ROOT="$(git replace --graft "$CUTOFF_SHA")"

# 2. Materialize the truncated history into a clean export
git filter-repo --force

# 3. Later, when an engineer needs pre-2023 blame or archaeology:
git remote add history-archive git@git.example.com:org/app-archive.git
git fetch history-archive 'refs/heads/*:refs/archive/*'
git replace "$CUTOFF_SHA" "$(git rev-parse archive/main)"
```

Once `git replace` links the boundary commit back to the archive pack, `git log` and `git blame` seamlessly traverse across the 2023 boundary as if the history had never been split.

## Failure Modes

- **Purged secrets surviving in forge reflogs or PR refs**: Running `git filter-repo` locally and force-pushing `main` does not remove leaked credentials from GitHub/GitLab pull-request refs (`refs/pull/*/head`) or server-side pack caches. You must rotate the exposed secret immediately, force-push all branches and tags, and contact forge support (or run `git gc --prune=now` on self-hosted servers) to purge unreachable objects.
- **Broken `git blame` across bulk reformatting**: A single formatting commit (e.g., `prettier`, `gofmt`, `black`) obscures the original authors of thousands of lines. Preserve blame accuracy by committing a `.git-blame-ignore-revs` file containing the full 40-character formatting commit hashes and configuring `git config blame.ignoreRevsFile .git-blame-ignore-revs`.
- **Lost commit-to-ticket traceability after hash rewrites**: Rewriting commit hashes breaks external links in Jira, Linear, or incident postmortems that reference old 7-character SHAs. Always pass `--preserve-commit-hashes` (or append `Original-Commit: <sha>` trailers via `filter-repo` commit callbacks) when migrating regulated or audited codebases.
- **Case-sensitivity collisions on macOS/Windows**: Linux repositories containing both `Makefile` and `makefile` (or `Config.go` and `config.go`) in historical commits fail to check out cleanly on case-insensitive filesystems. Normalize colliding paths during `filter-repo` migration or enable `git config core.ignorecase` awareness in pre-receive hooks.
