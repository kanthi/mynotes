---
title: Git as a Decentralization Primitive
---

# Git as a Decentralization Primitive

Before introducing ActivityPub servers or peer-to-peer overlays, engineers already have a complete set of decentralization primitives built into Git itself. Every repository can push to multiple independent remotes, transport history offline via self-contained bundles, conduct code review over plain-text patch series, and verify authorship cryptographically without trusting any hosting provider.

## Multi-Remote Topologies and Fan-Out Pushes

A local repository is never limited to a single `origin`. You can configure multiple remotes for independent mirrors (for example, a primary self-hosted Forgejo instance, a secondary GitLab mirror, and a cold-storage bare repo) or attach multiple push URLs to one remote so a single `git push` updates all mirrors:

```bash
# Add independent remotes
git remote add primary git@forge-a.example.org:platform/core.git
git remote add backup  git@forge-b.example.net:platform/core.git

# Or configure a single remote 'all' that pushes to both mirrors
git remote add all git@forge-a.example.org:platform/core.git
git remote set-url --add --push all git@forge-a.example.org:platform/core.git
git remote set-url --add --push all git@forge-b.example.net:platform/core.git

git remote -v
```

```text
all     git@forge-a.example.org:platform/core.git (fetch)
all     git@forge-a.example.org:platform/core.git (push)
all     git@forge-b.example.net:platform/core.git (push)
```

> [!WARNING]
> Multi-URL `git push` runs sequentially and is not transactional. If the first push succeeds and the second fails due to a network blip or non-fast-forward conflict, the mirrors diverge until you re-run `git push`. In CI mirrors, always monitor exit codes per remote and alert on partial failures.

## Offline and Air-Gapped Transport with `git bundle`

`git bundle` packages a set of refs and all reachable objects into a single binary file that behaves like a read-only remote. It works across air-gapped networks, object-storage buckets, or USB media without a running Git server.

The following runnable script creates a small repository, exports a full bundle and an incremental bundle, verifies both, and clones from the bundle in an isolated directory:

```bash
#!/usr/bin/env bash
set -euo pipefail

LAB="$(mktemp -d /tmp/git-bundle-lab.XXXXXX)"
trap 'rm -rf "$LAB"' EXIT

git init -b main "$LAB/src" >/dev/null
git -C "$LAB/src" config user.name "Alice"
git -C "$LAB/src" config user.email "alice@example.org"

echo "v1" > "$LAB/src/app.txt"
git -C "$LAB/src" add app.txt
git -C "$LAB/src" commit -m "feat: initial release" >/dev/null
git -C "$LAB/src" tag v1.0.0

# Create a full self-contained bundle
git -C "$LAB/src" bundle create "$LAB/full.bundle" --all
git -C "$LAB/src" bundle verify "$LAB/full.bundle"

# Add new work and export an incremental bundle (only commits after v1.0.0)
echo "v2" > "$LAB/src/app.txt"
git -C "$LAB/src" commit -am "feat: v2 update" >/dev/null
git -C "$LAB/src" bundle create "$LAB/inc.bundle" v1.0.0..main

# Clone from the full bundle into a new location, then fetch the incremental bundle
git clone "$LAB/full.bundle" "$LAB/dst" >/dev/null 2>&1
git -C "$LAB/dst" fetch "$LAB/inc.bundle" main:refs/remotes/bundle/main
git -C "$LAB/dst" merge --ff-only refs/remotes/bundle/main
git -C "$LAB/dst" log --oneline
```

Incremental bundles require the receiving repository to already hold the prerequisite commits (here, `v1.0.0`). `git bundle verify <file>` inside the target repository checks whether all prerequisites are satisfied before applying the bundle.

## Patch-Based Review: `format-patch`, `send-email`, and `b4`

The Linux kernel, Git itself, PostgreSQL, and QEMU operate without a centralized pull-request database by treating email and `public-inbox` archives as a distributed patch transport:

1. **Generate patches**: `git format-patch -v2 --cover-letter -o outgoing/ origin/main..HEAD` writes numbered RFC-2822 email files with commit metadata and diffstat.
2. **Send via SMTP**: `git send-email outgoing/*.patch` delivers the series to a mailing list (archived in Git via `public-inbox`, such as `lore.kernel.org`).
3. **Retrieve and apply with `b4`**: Maintainers run `b4 am <message-id>` to fetch the entire thread, automatically fold in `Reviewed-by:` / `Acked-by:` trailers from replies, verify DKIM/attestation signatures, and produce a clean `.mbx` ready for `git am`.

Because `public-inbox` stores every email as a commit in a Git repository, anyone can mirror the entire review history with `git clone --mirror`.

## Trusting History Without Trusting the Server

When repositories are replicated across untrusted mirrors, transport TLS/SSH only proves you talked to a mirror—not that the mirror did not rewrite commits. Cryptographic commit and tag signing (`gpg.format = ssh`) binds authorship directly to the DAG:

```bash
# Configure SSH signing with an allowed-signers file
git config --global gpg.format ssh
git config --global user.signingkey ~/.ssh/id_ed25519.pub
git config --global commit.gpgsign true
git config --global tag.gpgsign true
git config --global gpg.ssh.allowedSignersFile ~/.config/git/allowed_signers
```

Each line in `~/.config/git/allowed_signers` maps an identity to its public key:

```text
alice@example.org namespaces="git" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI...
```

Any client can then verify a mirrored branch or release tag locally with `git verify-commit HEAD` or `git verify-tag v1.0.0`, turning every mirror into a zero-trust content-delivery node.
