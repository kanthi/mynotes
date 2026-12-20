# Clean Source Releases with `git archive` and `git format-patch` / `git am`

Not every consumer needs a full Git repository. Downstream OS packagers (NixOS, Debian, Fedora, Arch) want a **clean, deterministic source tarball** with no `.git` directory, while mailing-list projects (Linux kernel, Git, QEMU) exchange **commit-preserving patch series** that can be reviewed line-by-line in email or applied offline.

![Comparison of git archive release tarballs and git format-patch / git am patch workflows](../../../images/diagram-vcs-patch-and-archive-flow.svg)

## Deterministic source tarballs with `git archive`

Generate a compressed tarball straight from any tag or commit—ignoring untracked files, build artifacts, and your working tree:

```bash
git archive --format=tar.gz \
  --prefix=mytool-2.4.0/ \
  -o mytool-2.4.0.tar.gz \
  v2.4.0
```

Because `git archive` reads directly from the Git object database at `v2.4.0`, it produces the exact same file tree every time regardless of what sits in your local directory.

### Excluding CI/internal files with `.gitattributes`

Keep dev-only files (CI configs, internal scripts, large test fixtures) out of release tarballs using `export-ignore`:

```text
.github/        export-ignore
.gitignore      export-ignore
.gitattributes  export-ignore
internal/       export-ignore
```

And inject the commit hash or tag automatically into a version file using `export-subst`:

```text
VERSION.txt     export-subst
```

Inside `VERSION.txt`:

```text
commit=$Format:%H$
describe=$Format:%(describe:tags=true)$
```

> [!TIP]
> **Reproducibility check:** Two runs of `git archive --format=tar` on the same tag produce bit-identical bytes. For `.tar.gz`, pass `-c tar.tar.gz.command="gzip -n"` so gzip omits volatile timestamp headers.

## Commit-preserving patch series with `git format-patch`

When you want to send a multi-commit feature branch without pushing to a shared server, export each commit as a numbered mbox patch file:

```bash
# Export every commit on feature not yet in main, plus a cover letter
git format-patch --cover-letter -o patches/ main..feature
```

This creates:

```text
patches/
├── 0000-cover-letter.patch
├── 0001-parser-handle-empty-input.patch
├── 0002-cli-add-json-flag.patch
└── 0003-tests-cover-json-output.patch
```

Each `.patch` file preserves the author, timestamp, commit message, `Signed-off-by` trailers, and unified diff.

### Applying patch series cleanly with `git am`

On the receiving repository, apply the series back as real Git commits:

```bash
git am -3 patches/0001-*.patch patches/0002-*.patch patches/0003-*.patch
```

The `-3` (`--3way`) flag tells Git to fall back to a proper 3-way merge using the blob SHAs recorded in the patch header if the target branch moved slightly since the patches were created.

If a patch stops on a conflict:

```bash
# 1. Inspect and resolve the conflict, then stage it
git add path/to/file

# 2. Resume applying the remaining patches
git am --continue

# Or abort and restore the branch cleanly
git am --abort
```

## Choosing the right export tool

| Tool | Includes `.git` history? | Preserves exact commit SHAs? | Best suited for |
| :--- | :--- | :--- | :--- |
| **`git archive`** | No | No (source tree only) | Release tarballs, Nix/RPM/DEB packaging, vendor drops |
| **`git format-patch` / `git am`** | No (only selected range) | No (creates new SHAs on replay) | Email review, upstream contributions, small patch queues |
| **`git bundle`** | Yes (full or incremental) | **Yes** | Air-gapped syncs, exact backups, CI clone pre-seeding |

## Related chapters

- [`export-ignore` and archive](../../01-git-foundations/05-ignore-attributes-lfs/03-export-ignore-and-archive.md) — `.gitattributes` export controls
- [Offline transport with `git bundle`](../01-internals/08-git-bundle-and-offline-transport.md) — preserving exact SHAs across air-gaps
- [Trailers and mailmap](../../02-everyday-workflows/01-commits-and-history/08-trailers-and-mailmap.md) — `Signed-off-by` and `Reviewed-by` conventions
