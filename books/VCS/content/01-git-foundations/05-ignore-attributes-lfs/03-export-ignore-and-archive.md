---
title: export-ignore and git archive
---

# export-ignore and git archive

Source repositories contain files that belong in version control but have no place in release tarballs, container build contexts, or downstream package distributions: CI workflows, editor configs, test fixtures, documentation sources, and `.gitignore` itself. Git solves this separation cleanly through the `export-ignore` attribute and `git archive`.

## How `git archive` Builds Reproducible Archives

`git archive` reads a tree-ish (`HEAD`, a tag like `v2.4.0`, or a commit SHA) directly from the Git object database and streams a `.tar`, `.tar.gz`, or `.zip` archive without touching the working tree or including untracked files.

```bash
# Create a gzipped tarball from tag v2.4.0 with a top-level directory prefix
git archive --format=tar.gz --prefix=myservice-2.4.0/ -o myservice-2.4.0.tar.gz v2.4.0
```

Because `git archive` reads committed tree objects rather than the working directory:

- Dirty working-tree edits and untracked build artifacts are never leaked into release archives.
- File timestamps in the archive header are set to the commit's author/committer timestamp rather than `mtime` on disk, making archives byte-for-byte reproducible across machines for the same commit and Git version.

## Excluding Files with `export-ignore`

When a path matches `export-ignore` in `.gitattributes`, `git archive` omits that file or directory from the generated archive while keeping it fully tracked in Git history.

```gitattributes
# .gitattributes — exclude repository metadata and dev-only files from archives
.gitattributes          export-ignore
.gitignore              export-ignore
.gitmodules             export-ignore
.editorconfig           export-ignore
.github/                export-ignore
.vscode/                export-ignore
docs/                   export-ignore
tests/                  export-ignore
*.test.go               export-ignore
Makefile                export-ignore
```

> [!NOTE]
> Trailing slashes on directory names (`docs/`) are valid in `.gitattributes` when matching directory entries for `export-ignore`, or you can use `docs/**` if you want to match contents explicitly. Always verify the exact archive manifest rather than assuming a glob matched.

By default, `git archive` reads `.gitattributes` from the **tree being archived** (for example, `v2.4.0`), not from uncommitted edits in your working tree. If you need to test `.gitattributes` changes before committing, either stage and commit on a temporary branch or pass `--worktree-attributes`:

```bash
# Test uncommitted .gitattributes rules against HEAD
git archive --worktree-attributes --format=tar HEAD | tar -t | sort
```

### Overriding `export-ignore` for Subdirectories

Because the last matching rule in `.gitattributes` wins, you can exclude a parent directory and re-include a specific file inside it using `-export-ignore`:

```gitattributes
scripts/                export-ignore
scripts/install.sh     -export-ignore
```

## Keyword Substitution with `export-subst`

The `export-subst` attribute tells `git archive` to expand `git log` pretty-format placeholders inside matching files during archive creation:

```gitattributes
# .gitattributes
VERSION_INFO            export-subst
```

```text
# VERSION_INFO (tracked in Git)
commit=$Format:%H$
short=$Format:%h$
ref_names=$Format:%D$
date=$Format:%cI$
```

When `git archive` exports `HEAD` or tag `v2.4.0`, `VERSION_INFO` in the archive expands to the exact commit SHA and ISO-8601 timestamp:

```text
commit=9f8e7d6c5b4a3f2e1d0c9b8a7f6e5d4c3b2a1f0e
short=9f8e7d6c
ref_names=HEAD -> main, tag: v2.4.0
date=2026-03-15T14:22:10+00:00
```

> [!WARNING]
> Only apply `export-subst` to small dedicated metadata files. Applying it to binary files corrupts them, and applying it to source files containing literal `$Format:...$` strings (such as Go or shell format templates) causes unintended replacements.

## Production Use Cases

### 1. Reproducible Release Artifacts

Software forges (GitHub, GitLab, Gitea) generate tag download tarballs (`Source code (tar.gz)`) using `git archive` under the hood. Any path marked `export-ignore` is automatically stripped from forge-generated source tarballs, reducing download size and removing CI scripts from downstream Linux distro packaging.

### 2. Clean Docker / OCI Build Contexts

Passing a `git archive` stream directly to `docker build` guarantees that neither `.git/`, `.env`, nor `node_modules` enters the build context:

```bash
git archive --format=tar HEAD | docker build -t myapp:build -
```

### 3. Verifying Archive Contents in CI

Before cutting a release, inspect the exact file list produced by `git archive` to confirm no secrets, large fixtures, or CI configs remain:

```bash
# List every file that will appear in the release tarball
git archive --format=tar HEAD | tar -tf - | sort
```

## Failure Modes and Pitfalls

| Failure Mode | Cause | Resolution |
| :--- | :--- | :--- |
| Excluded file still appears in archive | Tested with uncommitted `.gitattributes` without `--worktree-attributes` | Commit `.gitattributes` or pass `--worktree-attributes` |
| Submodules are empty directories in archive | `git archive` does not recurse into submodules | Use `git-archive-all` or vendor/bundle submodule trees explicitly |
| Missing `export-ignore` on `.gitattributes` itself | `.gitattributes` is tracked like any file | Add `.gitattributes export-ignore` to `.gitattributes` |
| Checksum mismatch across Git versions | `git archive` gzip compression or tar headers can vary across `tar`/zlib versions | Pin the build container or publish `.tar` + external `zstd`/`gzip -n` compression |
