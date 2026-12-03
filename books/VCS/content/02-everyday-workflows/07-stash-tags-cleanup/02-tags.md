---
title: Tags
---

# Tags: Lightweight vs Annotated

A Git tag binds a human-readable name under `refs/tags/` to an object in the repository—almost always a commit. Unlike branches, tags are designed to stay fixed once created. Git provides two distinct tag mechanisms: **lightweight tags** (plain references) and **annotated tags** (first-class objects in the object database).

## Object Database Internals

The difference between lightweight and annotated tags is structural, not cosmetic.

### Lightweight Tags

A lightweight tag is a single reference file (or packed-ref entry) pointing directly to a commit object's hash. It stores no tagger identity, no timestamp, no message, and no cryptographic signature.

```bash
git tag v1.0.0-rc1
git cat-file -t v1.0.0-rc1
```

```text
commit
```

Inspecting `.git/refs/tags/v1.0.0-rc1` reveals only a 40-character SHA-1 (or 64-character SHA-256) hash.

### Annotated Tags

An annotated tag creates a dedicated `tag` object in `.git/objects/` and points `refs/tags/<name>` at that tag object, which in turn points to the target commit.

```bash
git tag -a v1.0.0 -m "Release 1.0.0: initial production cut"
git cat-file -t v1.0.0
git cat-file -p v1.0.0
```

```text
tag
object 4b825dc642cb6eb9a060e54bf8d69288fbee4904
type commit
tag v1.0.0
tagger Ada Lovelace <ada@example.com> 1764774400 +0000

Release 1.0.0: initial production cut
```

| Property | Lightweight Tag | Annotated Tag |
| :--- | :--- | :--- |
| Git object created | None (ref only) | `tag` object in `.git/objects/` |
| Tagger name, email, date | No | Yes |
| Tag message | No | Yes |
| Cryptographic signature | No | Yes (`-s` / `-u`) |
| Seen by `git describe` by default | No (requires `--tags`) | Yes |
| Pushed by `--follow-tags` | No | Yes |

> [!TIP]
> Use annotated (and preferably signed) tags for every release, deployment, or shared milestone. Reserve lightweight tags for temporary local markers that you do not intend to push.

## Creating, Signing, and Verifying Tags

Modern release pipelines rely on signed annotated tags to establish provenance before building artifacts. Git supports both GPG and SSH keys for signing; SSH signing is the standard choice in 2025–2026 because teams already manage SSH keys via hardware tokens or agent forwarding.

```bash
# Configure SSH-based tag and commit signing
git config --global gpg.format ssh
git config --global user.signingkey ~/.ssh/id_ed25519.pub
git config --global tag.gpgSign true

# Create a signed annotated tag (prompts or uses ssh-agent)
git tag -s v1.4.0 -m "Release 1.4.0"

# Tag an older commit explicitly
git tag -s v1.3.9 9fceb02 -m "Backport security patch 1.3.9"
```

To verify a signed tag locally or in CI, configure an `allowedSignersFile` and run `git verify-tag`:

```bash
git config gpg.ssh.allowedSignersFile .gitsigners
git verify-tag v1.4.0
```

## Sharing and Deleting Tags

`git push` does not transfer tags automatically. Pushing tags explicitly prevents accidental publication of local scratch markers.

```bash
# Push a single release tag
git push origin v1.4.0

# Push commits along with any reachable annotated tags
git push --follow-tags origin main
```

> [!WARNING]
> Avoid `git push --tags` in shared repositories. It pushes every local tag—including temporary lightweight tags—to the remote, polluting the shared namespace.

If a tag was pushed by mistake and must be removed from the remote:

```bash
# Delete locally and on the remote
git tag -d v1.4.0-oops
git push origin --delete v1.4.0-oops
```

## Tagging in 2025–2026 Release Workflows

In ecosystem package managers (Go modules, Rust crates, container image builders, and GitHub/GitLab releases), tags act as immutable version coordinates:

1. **Tag on the exact release commit on `main` (or a release branch)** rather than tagging a feature branch before merge.
2. **Use `tag.sort = -v:refname`** in your Git config so `git tag -l` orders `v1.10.0` above `v1.9.0` instead of sorting lexicographically.
3. **Combine annotated tags with CI provenance**: trigger release builds on `refs/tags/v*` only when the tag is signed or protected by repository tag rulesets.

## Failure Modes

### Moving a Tag After Publication

Running `git tag -f v1.4.0` and force-pushing (`git push -f origin v1.4.0`) breaks downstream caches. By default, `git fetch` does **not** overwrite an existing local tag if the remote tag moves:

- Developers who fetched `v1.4.0` before the force-push silently keep the old commit.
- Package proxies (such as `proxy.golang.org`) cache checksums permanently and fail verification when a tag changes.

If a tag was published against the wrong commit, increment the patch version (`v1.4.1`) instead of rewriting `v1.4.0`. If you must synchronize a forcibly moved tag locally, pass `--force`:

```bash
git fetch --tags --force origin
```

### Lightweight Tags Breaking `git describe`

Build scripts that call `git describe` without `--tags` ignore lightweight tags completely, either falling back to an older annotated tag or failing with `fatal: No annotated tags can describe ...`. See [git describe](06-git-describe.md) for how tag types affect version string generation.
