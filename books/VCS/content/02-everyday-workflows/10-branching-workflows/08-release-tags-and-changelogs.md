---
title: Release Tags and Changelogs
---

# Release Tags and Changelogs

Branches track moving lines of development; release tags pin immutable points in history so builds, security audits, and package registries resolve to the exact same commit forever.

## Lightweight, Annotated, and Signed Tags

Git implements two distinct tag mechanisms under `.git/refs/tags/`:

- **Lightweight tag**: A plain reference file containing a 40-character (or 64-character SHA-256) commit hash. It stores no author, timestamp, or message, and `git describe` ignores it by default.
- **Annotated tag**: A first-class Git object stored in `.git/objects/` with its own object ID, tagger identity, timestamp, release message, and optional cryptographic signature.

Production releases must always use annotated—and ideally signed—tags.

### Signing Release Tags with SSH Keys

Since Git 2.34, SSH signing has largely replaced GPG for developer and CI release workflows because teams already manage SSH keys via hardware tokens or agent forwarding.

```bash
# Configure SSH signing in the repository or globally
git config user.signingkey ~/.ssh/id_ed25519.pub
git config gpg.format ssh
git config gpg.ssh.allowedSignersFile ~/.config/git/allowed_signers

# Register trusted signers (email + public key)
echo "release@example.com $(cat ~/.ssh/id_ed25519.pub)" >> ~/.config/git/allowed_signers

# Create a signed annotated tag
git tag -s v1.4.0 -m "Release v1.4.0"

# Verify the tag signature and inspect tag metadata
git tag -v v1.4.0
```

```text
object 8a3f9c12e4b019d2f7a1c8e3d5b7a9c1e3f5a7b9
type commit
tag v1.4.0
tagger Alice Engineer <release@example.com> 1775120400 +0000

Release v1.4.0
Good "git" signature for release@example.com with ED25519 key SHA256:...
```

> [!IMPORTANT]
> Always push tags explicitly with `git push origin v1.4.0` or `git push --follow-tags`. A plain `git push` does not transfer tags, and `git push --tags` pushes every local tag—including temporary or unreviewed ones.

## Versioning and Tag Protection

Most ecosystems pair annotated tags with **Semantic Versioning (SemVer 2.0.0)**: `vMAJOR.MINOR.PATCH` (for example, `v2.3.1`), plus optional pre-release identifiers (`v2.4.0-rc.1`).

- **MAJOR**: Incompatible API or behavioral changes.
- **MINOR**: Backward-compatible new functionality.
- **PATCH**: Backward-compatible bug fixes.

### Tag Immutability in Production

Once a tag is pushed to a shared remote, treat it as permanent. Package managers (Go module proxy, Cargo, npm, PyPI) and CI artifact caches checksum the tarball produced for a given tag. Force-moving a tag with `git tag -f` causes checksum mismatch errors (`SECURITY ERROR: checksum mismatch`) for downstream consumers and breaks reproducible builds.

Configure **Tag Protection Rules** (GitHub Rulesets or GitLab Protected Tags) to block:

- Tag deletion (`git push origin :refs/tags/v1.4.0`).
- Force-updates to existing `v*` tags.
- Tag creation by anyone outside release maintainers or trusted CI workflows.

If a release is broken after tagging, ship a new patch tag (`v1.4.1`) rather than rewriting `v1.4.0`.

## Generating Changelogs from Commit History

Manual changelogs drift from reality. Automated changelog pipelines derive release notes directly from commit history between the previous tag and the new tag.

### Conventional Commits

Conventional Commits encode release semantics in the commit header:

```text
<type>(<optional-scope>)<!>: <description>

[optional body]

[optional footer(s)]
```

Common prefixes:
- `feat:` -> triggers a `MINOR` bump and appears under **Features**.
- `fix:` -> triggers a `PATCH` bump and appears under **Bug Fixes**.
- `feat!:` or `BREAKING CHANGE:` footer -> triggers a `MAJOR` bump and appears under **Breaking Changes**.
- `chore:`, `ci:`, `docs:`, `refactor:` -> typically omitted or grouped under maintenance.

### Inspecting Release Diffs with `git log` and `git shortlog`

Before generating a changelog, inspect the exact commit range since the last reachable tag:

```bash
# Find the latest annotated tag on the current branch
PREV_TAG=$(git describe --tags --abbrev=0 HEAD^)

# List commits between the previous tag and HEAD
git log --oneline --no-merges "${PREV_TAG}..HEAD"

# Group commits by author for contributor credits
git shortlog -sn --no-merges "${PREV_TAG}..HEAD"
```

### Automating Releases with `git-cliff` and `gh`

In 2025–2026 CI pipelines, tools like `git-cliff` (fast Rust binary parsing Conventional Commits) or `release-please` generate deterministic `CHANGELOG.md` entries, while `gh release create` publishes signed notes and binaries to GitHub Releases.

```bash
# Generate release notes for the current tag using git-cliff
git cliff --latest --strip header > RELEASE_NOTES.md

# Publish the GitHub Release from an existing signed tag
gh release create v1.4.0 \
  --title "v1.4.0" \
  --notes-file RELEASE_NOTES.md \
  ./dist/app-linux-amd64.tar.gz \
  ./dist/checksums.txt
```

If you do not enforce Conventional Commits, GitHub's `--generate-notes` flag generates categorized release notes directly from merged PR titles and labels:

```bash
gh release create v1.4.0 --generate-notes --verify-tag
```

The `--verify-tag` flag ensures `gh` fails rather than silently creating a lightweight tag if `v1.4.0` does not already exist on the remote.

## Failure Modes and Pitfalls

- **Shallow clones breaking `git describe`**: CI runners default to `git clone --depth=1`, which omits tag ancestry. `git describe --tags` fails with `fatal: No names found, cannot describe anything`. Fix this in CI with `fetch-depth: 0` (or `git fetch --tags --unshallow`).
- **Tag and branch name collisions**: Creating both a branch `v1.4.0` and a tag `v1.4.0` makes commands like `git checkout v1.4.0` ambiguous (`warning: refname 'v1.4.0' is ambiguous`). Prefix release branches (`release/1.4`) and reserve `vX.Y.Z` strictly for tags.
- **Lightweight tags missed by `--follow-tags`**: `git push --follow-tags` pushes annotated tags reachable from pushed commits, but ignores lightweight tags. If a release script creates `git tag v1.4.0` without `-a` or `-s`, the tag never reaches the remote.
- **Squash-merged PRs losing commit trailers**: When squashing a multi-commit PR on GitHub, the PR title becomes the commit subject. Ensure the PR title follows Conventional Commits (and enforce it with a PR lint check) so `git-cliff` and `release-please` classify the change accurately.
