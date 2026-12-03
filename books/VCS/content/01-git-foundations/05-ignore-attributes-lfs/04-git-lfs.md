---
title: Git LFS
---

# Git LFS

Git stores every version of every tracked file as a compressed object inside `.git/objects/` and transfers the entire reachable object history on `git clone`. For source code, delta compression inside packfiles keeps clones fast. For large binary assets—video renders, ML model weights, game textures, compiled SDKs, or datasets—every revision is incompressible relative to the previous one, causing `.git/` to balloon to tens of gigabytes and breaking developer workflows.

Git Large File Storage (Git LFS) solves this by replacing large blobs in the Git repository with tiny text **pointer files** while storing the actual binary payloads on an external LFS server fetched on demand.

## Architecture: Pointers, Filters, and Content-Addressed Storage

Git LFS operates through Git's standard `clean` and `smudge` filter hooks (configured in `.gitattributes` and `~/.gitconfig`) plus a `pre-push` hook:

```text
Working Tree (500 MB model.safetensors)
       │
       ├──[git add: clean filter]──▶ LFS Pointer (130 bytes) in Git Index & Commit
       │                             Payload cached in .git/lfs/objects/<sha256>
       │
       ├──[git push: pre-push hook]─▶ Uploads payload to LFS HTTPS endpoint
       │
       └──[git checkout: smudge filter]─▶ Downloads payload on demand into working tree
```

A Git LFS pointer file stored inside a commit looks like this:

```text
version https://git-lfs.github.com/spec/v1
oid sha256:4d7a214614ab2935c943f9e0ff69d22eadbb8f32b1258daaa5e2ca24d17e2393
size 524288000
```

The Git commit itself contains only those three lines (~130 bytes). Even across 500 commits of `model.safetensors`, Git's object database only grows by ~65 KB of pointer files.

## Installing and Tracking Files with Git LFS

Install the `git-lfs` binary from your OS package manager, then initialize the global filter configuration once per user account:

```bash
# Register clean, smudge, and process filters in ~/.gitconfig
git lfs install
```

Verify the filters are registered:

```bash
git config --global --get-regexp '^filter\.lfs\.'
```

```text
filter.lfs.clean git-lfs clean -- %f
filter.lfs.smudge git-lfs smudge -- %f
filter.lfs.process git-lfs filter-process
filter.lfs.required true
```

Inside a repository, declare which patterns should use LFS. `git lfs track` writes the corresponding `filter=lfs diff=lfs merge=lfs -text` rules into `.gitattributes`:

```bash
git lfs track "*.safetensors"
git lfs track "*.psd"
git lfs track "assets/audio/**"
```

Inspect the generated `.gitattributes` and **always commit `.gitattributes` alongside or before the tracked binary files**:

```gitattributes
*.safetensors filter=lfs diff=lfs merge=lfs -text
*.psd filter=lfs diff=lfs merge=lfs -text
assets/audio/** filter=lfs diff=lfs merge=lfs -text
```

```bash
git add .gitattributes
git commit -m "chore: configure Git LFS tracking for model weights and media"
```

> [!IMPORTANT]
> Committing a binary file *before* `.gitattributes` contains its `filter=lfs` rule stores the raw multi-megabyte blob directly in Git history, not in LFS. Always verify with `git lfs ls-files` before pushing.

## Verifying Tracked Objects and Bandwidth Control

Check which files in `HEAD` are managed by LFS versus regular Git blobs:

```bash
git lfs ls-files --size
```

```text
4d7a214614 * weights/model.safetensors (524 MB)
9a1c3f8821 * assets/audio/theme.wav (48 MB)
```

- `*` indicates the full binary object is present in your local `.git/lfs/objects/` cache.
- `-` indicates only the pointer is present locally (common after a sparse or skipped-smudge clone).

### Skipping or Filtering LFS Downloads in CI

CI pipelines that only run linters or unit tests on source code do not need to download gigabytes of media assets:

```bash
# Clone without downloading LFS payloads (pointers only)
GIT_LFS_SKIP_SMUDGE=1 git clone https://github.com/org/repo.git

# Later, fetch only the LFS objects matching a specific directory
git lfs pull --include="weights/small/**" --exclude=""
```

You can also configure permanent fetch filters in `.lfsconfig` (tracked in the repository) or `.git/config`:

```ini
# .lfsconfig
[lfs]
    fetchexclude = assets/raw-video/**
```

## Migrating Existing Blobs into Git LFS

If large binaries were already committed to Git history without LFS, simply running `git lfs track` only affects *future* commits; the old blobs remain inside `.git/objects/pack/` and continue bloating every clone.

Use `git lfs migrate` to rewrite history so past commits store LFS pointers instead:

```bash
# 1. Inspect which extensions consume the most space in history
git lfs migrate info --everything --top=10

# 2. Rewrite history to move all *.psd and *.bin files into LFS
git lfs migrate import --everything --include="*.psd,*.bin"

# 3. Force-push rewritten branches and tags (coordinate with team first)
git push --force --all
git push --force --tags
```

> [!CAUTION]
> `git lfs migrate import --everything` rewrites commit SHAs across all branches and tags. Every collaborator must re-clone or reset their local branches to match the rewritten remote history, and all LFS objects must be pushed before pruning local reflogs.

## Git LFS vs. Git Partial Clone

Modern Git (2.22+) supports **partial clones** (`git clone --filter=blob:limit=10m` or `--filter=blob:none`), which defer downloading large or unrequested blobs from the Git server without altering `.gitattributes` or introducing pointer files.

| Dimension | Git LFS | Git Partial Clone (`--filter=blob:none`) |
| :--- | :--- | :--- |
| Server storage | Dedicated LFS object store (S3/GCS-backed) | Standard Git object store on the Git host |
| Working-tree files | Transparent via `clean`/`smudge` filters | Transparent via lazy promisor fetch |
| Offline history access | Only cached LFS versions available | Only fetched blobs available offline |
| Storage quotas & billing | Separate LFS bandwidth/storage quotas on GitHub/GitLab | Counts toward normal Git repo size limits |
| Best fit | Multi-GB assets, ML weights, game binaries | Large monorepos with many text files and occasional binaries |

## Failure Modes and Recovery

| Failure Mode | Symptom | Root Cause | Fix |
| :--- | :--- | :--- | :--- |
| Pointer file on disk | `model.safetensors` is 130 bytes starting with `version https://git-lfs.github.com/spec/v1` | `git lfs install` was not run before cloning, or `GIT_LFS_SKIP_SMUDGE=1` was set | Run `git lfs install && git lfs pull` |
| Push rejected (`LFS object not found`) | Remote rejects push referencing an LFS pointer | Local `.git/lfs/objects/` missing payload or `pre-push` hook bypassed (`--no-verify`) | Fetch missing object or run `git lfs push --all origin <branch>` |
| LFS quota exhausted | Remote returns HTTP 403 / 507 on `git lfs push` | Hosting provider LFS storage or bandwidth cap exceeded | Prune unused assets, upgrade quota, or move artifacts to object storage (S3/OCI registry) |
| Untracked binary committed | `git lfs ls-files` does not list the file | Binary added before `.gitattributes` rule existed | Run `git lfs migrate import --include="<path>"` before pushing |
