---
title: 'git bundle: sneakernet a repository over a file'
---
# git bundle: sneakernet a repository over a file

`git bundle` packages Git objects and references into a single portable binary file. Unlike `tar` or `zip` archives of `.git/`, a bundle is a native Git transport format: you can `clone`, `fetch`, and `pull` directly from a `.bundle` file as if it were a remote repository over SSH or HTTPS.

## What is inside a bundle

A bundle file consists of two parts:
1. **A text header** listing the bundle format version (`# v2 git bundle` or `# v3 git bundle` for SHA-256/object-format extensions), any **prerequisite** commit OIDs (marked with `-`), and the **included references** with their target commit OIDs.
2. **A standard Git packfile** containing every commit, tree, and blob needed to bridge from the prerequisites to the included references.

Because a bundle is a packfile with a header, Git's delta compression applies. A full repository bundle is typically smaller than a compressed tarball of `.git/`, and an incremental bundle contains only the objects added since a known baseline commit.

## Creating full and incremental bundles

### Full repository bundle

To export an entire repository—all branches, tags, and `HEAD`—into one file:

```bash
git bundle create release-archive.bundle --all
```

If you only want specific branches and tags, list them explicitly (always include `HEAD` if recipients will run `git clone` on the bundle):

```bash
git bundle create app.bundle HEAD main release/2.4 v2.4.0
```

### Incremental bundles using commit ranges

When transferring updates to an air-gapped environment that already has an earlier baseline (for example, tag `v2.4.0` or a tracking tag `sneakernet-sync`), exclude the commits the recipient already possesses:

```bash
# Bundle only commits reachable from main that are not reachable from v2.4.0
git bundle create update-2.4-to-main.bundle v2.4.0..main
```

You can also use a time window when you know the recipient's last sync date, though explicit commit or tag ranges are safer because clocks and commit dates can drift:

```bash
git bundle create last-week.bundle --since=7.days main
```

After generating an incremental bundle, move a local tag forward so your next bundle starts where this one ended:

```bash
git tag -f sneakernet-sync main
```

## Verifying and inspecting a bundle

Before transferring a bundle across an air gap or applying it to a production mirror, inspect its header and verify its integrity.

List the refs advertised by the bundle:

```bash
git bundle list-heads update-2.4-to-main.bundle
```

```text
7c4e91a8d2f0c3b5a1e6d8f9021b3c4d5e6f7a8b refs/heads/main
```

Verify that the bundle is valid and check whether the current repository satisfies all prerequisites:

```bash
git bundle verify update-2.4-to-main.bundle
```

If you run `git bundle verify` inside a repository that has `v2.4.0`, Git reports that the bundle records 1 prerequisite and is okay to apply. If a prerequisite commit is missing, Git prints the exact missing commit OIDs and exits non-zero.

> [!TIP]
> To extract objects and print refs without modifying any local branches (low-level plumbing), use `git bundle unbundle file.bundle`. In day-to-day workflows, `git fetch` or `git pull` is safer because it routes updates through normal refspecs.

## Consuming a bundle

### Cloning from a full bundle

```bash
git clone app.bundle app-copy
cd app-copy
```

Git sets `origin` to the path of `app.bundle`. After cloning, point `origin` to your real remote if you later gain network access:

```bash
git remote set-url origin git@github.com:org/app.git
```

### Fetching or pulling from an incremental bundle

Inside the receiving repository, treat the bundle file path as the remote argument:

```bash
# Fetch into a dedicated remote-tracking namespace
git fetch /mnt/usb/update-2.4-to-main.bundle refs/heads/main:refs/remotes/sneakernet/main

# Inspect before merging
git log --oneline main..sneakernet/main

# Fast-forward local main
git merge --ff-only sneakernet/main
```

## Production use cases in 2025–2026

- **Air-gapped deployments and regulated environments**: Moving audited source trees and signed tags across physical security boundaries without exposing SSH/HTTPS endpoints.
- **CI/CD seed caches and `bundleURI`**: Large monorepos host pre-generated full bundles on a CDN or object store (S3/GCS). Clients or CI runners download the bulk packfile over HTTP CDN (`git clone --bundle-uri=...`) and then run a tiny incremental `git fetch` against the origin Git server, cutting clone times and server CPU load.
- **Offline backups**: Archiving a complete repository—including uncommitted branches if needed—into a single verifiable file that `git bundle verify` can integrity-check years later.

## Common failure modes

| Failure | Cause | Resolution |
| :--- | :--- | :--- |
| `error: Repository lacks these prerequisite commits` | Incremental bundle was created against a baseline commit that the receiving repo does not have. | Check `git bundle verify` output for the missing commit OID; recreate the bundle using a common ancestor tag or create a full `--all` bundle. |
| `warning: remote HEAD refers to nonexistent ref, unable to checkout` on `git clone` | Bundle was created with branch names only (no `HEAD` ref included). | Pass `-b main` to `git clone`, or include `HEAD` when running `git bundle create`. |
| Bundle silently omits a branch | Empty branch or negative range excluded all commits on that branch (`fatal: Refusing to create empty bundle`). | Verify the range with `git log <range>` before bundling. |
| Large bundle size despite small diff | Unrelated branches or unpruned build artifacts were included via `--all`. | Bundle explicit refs (`main v2.4.0`) instead of `--all`. |

## Related chapters

- [Fetch, Pull, and Push](01-fetch-pull-push.md)
- [Refspecs: how fetch and push map names](07-refspecs.md)
- [Forks vs Clones](10-forks-vs-clones.md)
