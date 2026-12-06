---
title: Interoperability
---

# Interoperability

Modern engineering organizations rarely operate a single homogeneous VCS client and server stack. Teams routinely bridge Git with Jujutsu (`jj`) on developer workstations, mirror legacy Subversion or Perforce depots during multi-year transitions, transfer repositories across air-gapped networks, and interoperate across Git SHA-1 and SHA-256 repositories. Interoperability layers translate object graphs, reference namespaces, and working-copy state between these systems without forcing an all-or-nothing tool switch.

## Colocated Git and Jujutsu (`jj`) Workspaces

Jujutsu (`jj`) uses Git as a storage and transport backend, allowing developers to adopt `jj` locally while collaborating seamlessly with teammates using standard `git` CLI and GitHub/GitLab pull requests. In a colocated repository, `.jj/` and `.git/` coexist in the same directory and share the same Git object database.

```bash
# Initialize jj inside an existing Git clone (colocated mode)
cd my-service
jj git init --colocate

# Inspect the shared DAG; jj automatically imports Git branches as bookmarks
jj log -r 'all()'

# Create a feature bookmark and push it to the Git remote
jj new main -m "feat: add rate limiter middleware"
# ... edit files ...
jj bookmark create feat/rate-limiter -r @
jj git push --bookmark feat/rate-limiter
```

Because `jj` maintains an anonymous working-copy commit (`@`) and updates Git's `HEAD` to detached state on every command, avoid running mutating `git` commands (`git commit`, `git rebase`) and `jj` commands interchangeably without letting `jj` snapshot first. Running `jj status` automatically reconciles any external `git` ref updates into `jj`'s operation log.

> [!NOTE]
> `jj` tracks *bookmarks* (formerly called branches) that do not auto-advance when you create a new commit on top of them. Before running `jj git push`, move your bookmark explicitly with `jj bookmark set <name> -r @-` (or `-r @`) so the remote Git branch updates to the intended commit.

## Bridging Legacy Centralized Systems

### Git and Subversion (`git-svn`)

When an organization maintains a legacy Subversion (`svn`) server alongside Git-native teams, `git-svn` acts as a bidirectional bridge. Each SVN revision maps to a linear Git commit carrying a `git-svn-id:` trailer in its message.

```bash
# Clone an SVN repository with standard trunk/branches/tags layout
git svn clone https://svn.example.com/repo/project \
  --stdlayout \
  --authors-file=authors.txt \
  project-git

cd project-git
# Pull new SVN revisions and rebase local Git commits on top
git svn rebase

# Push local linear Git commits back to SVN trunk
git svn dcommit
```

Because Subversion has no native concept of Git's non-linear merge commits, always rebase (`git rebase` or `git svn rebase`) rather than creating merge commits before running `git svn dcommit`.

### Git and Perforce (`git-p4`)

Game studios and hardware teams often keep massive binary assets in Perforce (`p4`) while allowing application developers to work in Git. `git-p4` imports changelists from a Perforce depot path and submits Git commits back via `p4 submit`:

```bash
# Sync a Perforce depot path into Git
git p4 clone //depot/services/telemetry@all telemetry-git
cd telemetry-git

# Fetch new changelists and rebase local work
git p4 sync
git rebase p4/master

# Submit Git commits back to Perforce as changelists
git p4 submit
```

## Transport and Offline Interoperability

### Git Protocol v2 and Bundle URIs

Modern Git clients (2.26+) default to Git wire protocol v2, which moves ref advertisement filtering to the server. In repositories with 100,000+ tags or CI refs, protocol v2 prevents clients from downloading megabytes of unused ref lists on every `git fetch`.

For high-latency or CDN-accelerated environments, Git's `bundle-uri` mechanism offloads the initial bulk object download to static HTTP object storage (S3/CloudFront/GCS) before falling back to the Git server for recent delta commits:

```bash
# Server-side: generate a pre-packaged bundle for CDN hosting
git bundle create /var/www/cdn/repo-base.bundle --all

# Client-side: clone using the bundle URI and fetch only the latest delta
git clone --bundle-uri=https://cdn.example.com/repo-base.bundle \
  https://git.example.com/platform/monorepo.git
```

### Air-Gapped Transfer with `git bundle`

When transferring commits across air-gapped security boundaries where SSH or HTTPS remotes are unreachable, `git bundle` packages a self-contained packfile with prerequisite commit checks:

```bash
# On the connected network: bundle commits since the last synced tag
git bundle create release-delta.bundle v2.4.0..main

# Verify the bundle contains all required objects before moving media
git bundle verify release-delta.bundle

# On the air-gapped network: fetch from the bundle file as if it were a remote
git fetch /media/usb/release-delta.bundle main:refs/remotes/incoming/main
```

## SHA-1 and SHA-256 Object Format Interoperability

Git supports SHA-256 repositories (`git init --object-format=sha256`), eliminating collision risks present in SHA-1. However, most hosted forges and CI integrations remain SHA-1-first. Because SHA-1 and SHA-256 produce different object IDs for identical trees and commits, a SHA-256 client cannot push directly to a SHA-1 remote without a translation layer.

Git's experimental `extensions.compatObjectFormat` allows a local repository to store objects in SHA-256 while maintaining a bidirectional loose-object mapping table to SHA-1 for remote transport:

```bash
# Initialize a SHA-256 repo with SHA-1 compatibility enabled
git init --object-format=sha256 my-secure-repo
cd my-secure-repo
git config extensions.compatObjectFormat sha1
```

> [!WARNING]
> Forge support for `compatObjectFormat` and native SHA-256 remotes remains uneven across hosted providers and third-party libraries (`libgit2`, `go-git`). Verify every CI runner, webhook consumer, and dependency scanner in your pipeline before enabling SHA-256 on shared production repositories.

## Failure Modes

- **Non-linear merge commits breaking `git-svn dcommit`**: Pushing a Git merge commit to Subversion flattens the second parent's history or fails outright. Enforce linear history (`git pull --rebase` and `git merge --ff-only`) on any branch synced with `git-svn` or `git-p4`.
- **Line-ending and executable-bit corruption across bridges**: Perforce and Windows SVN clients store CRLF endings and custom file-type flags (`+x`, `symlink`) differently from Git's `100644`/`100755`/`120000` tree modes. Commit an explicit `.gitattributes` (`* text=auto eol=lf`) on the Git side so cross-platform bridges do not generate phantom whitespace diffs on every sync.
- **Orphaned `git` vs `jj` working-copy state**: Running `git checkout` or `git reset --hard` inside a colocated `jj` repository while uncommitted files exist can confuse developers expecting Git's staging area (`index`). Standardize on either `jj` or `git` for working-copy mutations within a single workspace, and use `jj` only for inspection if your workflow depends on `git add -p` staging semantics.
- **Unverified bundles failing mid-import**: Copying a partial `git bundle` that lacks prerequisite base commits fails on the air-gapped side with `fatal: Repository lacks these prerequisite commits`. Always run `git bundle verify` against a clone that matches the destination's known base ref before moving the file.
