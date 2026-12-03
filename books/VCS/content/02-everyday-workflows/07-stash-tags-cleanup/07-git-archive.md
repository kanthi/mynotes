---
title: git archive
---

# git archive

`git archive` exports a clean snapshot of any commit, tag, or tree into a `.tar`, `.tar.gz`, or `.zip` archive without including `.git/` metadata, untracked local files, or ignored build artifacts. Package managers, release pipelines, and source-distribution builders rely on it instead of `tar` because `git archive` produces deterministic, clean source trees directly from the object database.

## Basic Usage and Output Formats

`git archive` reads from a tree-ish (`HEAD`, a release tag, a commit hash, or a subdirectory such as `v1.4.0:src/`). When `-o` (`--output`) is specified, Git infers the archive format from the file extension:

```bash
# Create a gzip-compressed tarball with a top-level directory prefix
git archive --prefix=myapp-1.4.0/ -o myapp-1.4.0.tar.gz v1.4.0

# Create a ZIP archive from HEAD
git archive --format=zip --prefix=myapp-head/ -o myapp-head.zip HEAD

# Export only the cmd/ subdirectory
git archive --prefix=cmd/ -o cmd.tar.gz HEAD:cmd
```

> [!IMPORTANT]
> Always include a trailing slash in `--prefix=myapp-1.4.0/`. Without the trailing slash, Git prepends `myapp-1.4.0` directly to every filename (`myapp-1.4.0README.md`) instead of creating a top-level directory.

To extract an archive directly into a target directory without writing an intermediate file:

```bash
mkdir -p /tmp/release-tree
git archive v1.4.0 | tar -x -C /tmp/release-tree
```

## Controlling Archive Contents with `.gitattributes`

Release tarballs rarely need CI workflows, local editor configs, or test fixtures. You can exclude paths from `git archive` by marking them `export-ignore` in `.gitattributes`:

```text
# .gitattributes
.github/        export-ignore
.gitignore      export-ignore
.gitattributes  export-ignore
tests/          export-ignore
*.golden        export-ignore
```

You can also inject commit metadata into a file during export using `export-subst`:

```text
# .gitattributes
VERSION.txt     export-subst
```

```text
# VERSION.txt
commit=$Format:%H$
date=$Format:%cI$
describe=$Format:%(describe:tags=true)$
```

When `git archive` runs against a committed tree, Git reads `.gitattributes` from that tree by default. To apply uncommitted `.gitattributes` rules from the working tree, pass `--worktree-attributes`.

> [!NOTE]
> `export-ignore` affects only `git archive` (and GitHub/GitLab's generated source tarballs, which use `git archive` under the hood). It does not remove files from `git clone` or `git checkout`.

## Reproducibility and Determinism

Running `tar -czf release.tar.gz .` on a working directory embeds current filesystem timestamps, local user/group IDs, and whatever untracked or ignored files happen to sit on disk. By contrast, `git archive`:

1. Sets all file modification times inside the tar archive to the **commit timestamp** of the archived commit (or current time if archiving a raw tree hash).
2. Normalizes file ownership (`root:root`) and permissions (`0644` or `0755`).
3. Emits entries in canonical Git tree order.

For byte-for-byte reproducible `.tar.gz` artifacts across different build machines, pipe uncompressed `git archive --format=tar` through `gzip -n` (which omits the gzip header timestamp) or `zstd`:

```bash
git archive --format=tar --prefix=myapp-1.4.0/ v1.4.0 | gzip -n > myapp-1.4.0.tar.gz
```

## Failure Modes

### Submodules Are Empty Directories

`git archive` does **not** recurse into Git submodules. A submodule appears in the resulting archive as an empty directory. Projects that distribute vendored dependencies via submodules must either vendor them in-tree, use a wrapper script (such as `git-archive-all`), or build release tarballs in CI after `git submodule update --init`.

### `--remote` Disabled on Most Hosted Platforms

Although `git archive --remote=ssh://...` exists to request an archive from a remote server without cloning, major hosts (GitHub, GitLab, Bitbucket) disable `git-upload-archive` over SSH/HTTPS for security and resource reasons. Fetch the release tag locally (or use the host's REST API archive endpoint) instead.
