# Offline Transport and Air-Gapped Repos with `git bundle`

`git bundle` packs commits, references, and packfile objects into a **single portable binary file** that behaves just like a remote repository. Unlike `git archive` (which strips history) or `git format-patch` (which creates new commit SHAs when applied), a bundle preserves **exact commit SHAs, branches, tags, and merge topology** across USB drives, S3 buckets, SCP transfers, or air-gapped networks.

![Offline and air-gapped Git repository transport using git bundle](../../../images/diagram-vcs-bundle-offline-transport.svg)

## Creating a full self-contained bundle

To package an entire repository (all branches, tags, and reachable commits) into one file:

```bash
git bundle create repo-full.bundle --all
```

Check the bundle header and integrity before copying it anywhere:

```bash
git bundle verify repo-full.bundle
```

The output lists every ref inside the bundle and confirms `repo-full.bundle is okay` with zero missing prerequisites.

## Cloning and fetching from a bundle

A bundle works anywhere a remote URL is accepted:

```bash
# Clone the full repo with no network access
git clone repo-full.bundle my-repo

# Inspect what refs the bundle contains without cloning
git bundle list-heads repo-full.bundle
```

If you clone from a bundle, `origin` points to the `.bundle` file path—repoint `origin` to your real internal server afterward if needed:

```bash
git remote set-url origin https://git.internal.example/team/my-repo.git
```

## Incremental bundles for fast updates

Once the offline side already has an older snapshot, you only need to ship **new commits** since the last known tag or branch commit:

```bash
# On the connected machine: record a marker tag after each sync
git bundle create sync-2026-12-20.bundle last-sync..main
git tag -f last-sync main
```

On the offline machine, verify prerequisites first—Git refuses to apply an incremental bundle if the prerequisite SHA is missing:

```bash
git bundle verify sync-2026-12-20.bundle
git fetch ./sync-2026-12-20.bundle main:refs/remotes/bundle/main
git merge --ff-only refs/remotes/bundle/main
```

> [!IMPORTANT]
> **Prerequisite safety:** Because `git bundle verify` checks the exact commit DAG, an incremental bundle can never silently corrupt or truncate repository history. If a sync is skipped, generate a wider range (`older-tag..main`) or pass `--all`.

## Common production use cases

| Scenario | Command pattern | Why `git bundle` wins |
| :--- | :--- | :--- |
| **Air-gapped transfer** | `git bundle create update.bundle base..main` | One checksummed file to scan, sign, and carry across the gap |
| **CI clone acceleration** | Pre-seed `repo.bundle` in object storage, clone locally, then `git fetch` delta | Replaces heavy HTTPS clone traffic on hundreds of runners |
| **Point-in-time backup** | `git bundle create backup-$(date +%F).bundle --all` | Single-file, atomic snapshot verifiable with `git bundle verify` |
| **Offline code review** | Bundle a single feature branch `main..feature` | Preserves exact commit graph and signatures for `git log --show-signature` |

## Verifying integrity in automation

Before accepting a bundle in a restricted environment, verify both its Git structure and its cryptographic checksum:

```bash
sha256sum -c repo-full.bundle.sha256
git bundle verify repo-full.bundle
```

## Pitfalls

- **Detached commits are skipped:** `git bundle create` only includes commits reachable from named refs (branches, tags, or `HEAD`). Create a tag or branch for any WIP commit you want included.
- **Submodules are separate repositories:** A bundle does not embed submodule objects. Bundle each submodule independently if the target environment has no network access.
- **Git LFS blobs are not inside bundles:** Pack LFS objects separately with `git lfs fetch --all` and mirror the `.git/lfs/objects/` directory if the repo uses LFS.

## Related chapters

- [Packfiles and log](03-packfiles-and-log.md) — how Git packs objects for transport
- [Enterprise and air-gap operations](../../05-operating/10-enterprise-and-airgap/00-theory.md) — operating Git forges offline
- [Source releases with `git archive` and `git format-patch`](../04-performance-and-scale/06-git-archive-and-export-workflows.md) — when to ship tarballs or patch series instead
