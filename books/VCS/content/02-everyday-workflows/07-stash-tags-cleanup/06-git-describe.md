---
title: 'git describe: name a commit from nearby tags'
---

# git describe: name a commit from nearby tags

`git describe` derives a human-readable, monotonically sortable version identifier for any commit by walking backward through the commit DAG until it reaches the nearest reachable tag. Instead of embedding an opaque commit hash into a binary or container image, build systems use `git describe` to produce strings like `v2.4.0-14-g9a3f1c2`.

## Anatomy of `git describe` Output

When `HEAD` sits directly on a tagged commit, `git describe` prints only the tag name:

```text
v2.4.0
```

When `HEAD` is ahead of the nearest reachable annotated tag, `git describe` prints three components separated by hyphens:

```text
v2.4.0-14-g9a3f1c2
└─┬──┘ └┬┘ └┬─────┘
  │     │   └─ 'g' (for Git) + abbreviated commit hash
  │     └───── number of commits on top of the tag
  └─────────── nearest reachable tag
```

The `g` prefix before the hash is intentional: it distinguishes the Git object ID from numeric build numbers and identifies the VCS tool in cross-tool build pipelines.

## Essential Flags

By default, `git describe` considers **only annotated tags** reachable from `HEAD`. Lightweight tags and branches are ignored unless explicitly enabled.

| Flag | Behavior | Production Use |
| :--- | :--- | :--- |
| `--tags` | Include lightweight tags as well as annotated tags | Repos that tag releases with lightweight tags |
| `--all` | Match any ref under `refs/` (`heads/`, `remotes/`, `tags/`) | Internal tooling when no tags exist |
| `--dirty[=<mark>]` | Append `-dirty` (or `<mark>`) if tracked files have uncommitted changes | Preventing unversioned local builds from masquerading as clean releases |
| `--always` | Fall back to the abbreviated commit hash if no tag is reachable | Early-stage repos or shallow clones |
| `--match <glob>` | Only consider tags matching `<glob>` (repeatable) | Monorepos with per-service tags (`api-v*`, `web-v*`) |
| `--exclude <glob>` | Ignore tags matching `<glob>` | Skipping pre-release tags (`*-rc*`, `*-alpha*`) |
| `--first-parent` | Follow only the first parent on merge commits | Counting PR merges on `main` rather than individual feature commits |
| `--abbrev=<n>` | Set minimum hash length (default `7`; `0` suppresses `-N-gHASH` to print only the tag) | Mapping a commit back to its exact base tag |

## Runnable Example: Build-Time Version Injection

Create a small repository to observe how `git describe` behaves across commits, branches, and dirty working trees:

```bash
mkdir -p /tmp/describe-lab && cd /tmp/describe-lab
git init -b main

echo "v1" > version.txt
git add version.txt && git commit -m "chore: initial release"
git tag -a v1.0.0 -m "Release 1.0.0"

git describe --dirty --always
```

```text
v1.0.0
```

Add two commits and modify a tracked file without committing:

```bash
echo "feat a" >> app.txt && git add app.txt && git commit -m "feat: add a"
echo "feat b" >> app.txt && git add app.txt && git commit -m "feat: add b"
echo "uncommitted" >> app.txt

git describe --dirty=-dev --always
```

```text
v1.0.0-2-g<7-char-hash>-dev
```

In Go, Rust, or container builds, inject this output at build time rather than hardcoding version strings in source files:

```bash
VERSION=$(git describe --tags --dirty --always --match 'v[0-9]*')
go build -ldflags "-X main.version=${VERSION}" ./cmd/server
```

Clean up the temporary directory:

```bash
rm -rf /tmp/describe-lab
```

## Monorepo Tag Filtering

In a monorepo where multiple services share one Git history, an unfiltered `git describe` will pick whichever service tagged most recently. Scope the search with `--match`:

```bash
git describe --match "payments-v*" --exclude "*-rc*" --dirty --always
```

## Failure Modes

### Shallow Clones in CI (`fatal: No names found`)

Most CI runners (including `actions/checkout` with default settings) perform a shallow clone (`--depth=1`) without fetching tag history. When `git describe` walks backward from `HEAD`, it hits the shallow boundary before reaching any tag and fails:

```text
fatal: No names found, cannot describe anything.
```

Fix this in CI by fetching full history and tags (`fetch-depth: 0` in `actions/checkout`, or `git fetch --unshallow --tags`), and pass `--always` as a fallback so non-release builds never crash.

### Lightweight Tags Silently Ignored

If a team creates lightweight tags (`git tag v1.2.0` without `-a` or `-s`), `git describe` skips them and reports distance from an older annotated tag—or fails completely. Either enforce annotated tags (see [Tags: Lightweight vs Annotated](02-tags.md)) or pass `--tags` explicitly in build scripts.

### Untracked Files Do Not Trigger `--dirty`

`git describe --dirty` checks only **tracked** files in the working tree and index. An untracked file that is compiled into a binary will not append `-dirty` unless it is staged first.
