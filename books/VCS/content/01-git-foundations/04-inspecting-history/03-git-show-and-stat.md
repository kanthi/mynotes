---
title: git show and --stat
---

# git show and --stat

`git show` is Git's polymorphic object inspector. Unlike `git log`, which walks a graph of commits, `git show` inspects one or more specific objects—commits, annotated tags, trees, or blobs—and formats each according to its object type.

## Inspecting Any Git Object Type

| Target Argument | Object Type | Output Produced |
| :--- | :--- | :--- |
| `git show HEAD` / `<sha>` | Commit | Author/date metadata, message, and patch against parent |
| `git show v2.1.0` | Annotated Tag | Tagger metadata, tag message, GPG/SSH signature, and tagged commit |
| `git show HEAD:src/` | Tree | Directory listing of filenames in `src/` at `HEAD` |
| `git show HEAD~3:app.py` | Blob | Exact raw contents of `app.py` three commits ago |
| `git show :0:app.py` | Index Blob | Staged contents of `app.py` in the index (stages `:1:`, `:2:`, `:3:` during merge conflicts) |

Retrieving a historical file without modifying the working tree or index:

```bash
git show main~5:config/prod.yaml > /tmp/old-prod.yaml
```

## Diffstat and Summary Flags

Full unified diffs can span thousands of lines. Both `git show` and `git log` accept diff-summary flags to inspect scope before reading patches:

| Flag | Output Format | Best Use Case |
| :--- | :--- | :--- |
| `--stat` | File paths, `+/-` bar graph, insertion/deletion totals | Quick human overview of blast radius |
| `--numstat` | Tab-separated `<added>\t<deleted>\t<path>` | Parsing churn metrics in scripts (`-` for binary files) |
| `--shortstat` | Single summary line (`N files changed, X insertions(+), Y deletions(-)`) | High-level commit size reporting |
| `--name-only` | Changed file paths, one per line | Piping file lists to linters or `xargs` |
| `--name-status` | Status letter (`A`, `M`, `D`, `R100`) + file path | Distinguishing additions, modifications, and renames |
| `--summary` | Mode changes (`100644` -> `100755`), creations, deletions, renames | Auditing permission or structural changes |

```bash
# Show only commit metadata and file-level stat (suppress the full patch)
git show --stat HEAD

# Machine-readable file statuses without the commit message
git show --name-status --format="" HEAD
```

> [!TIP]
> On wide file paths, `--stat` truncates long filenames with `...`. Pass `--stat=120,80` (120 total columns, 80 for the filename) or `--stat-width=120` to prevent truncation in terminals or CI logs.

## Auditing Merge Commits: Combined Diff vs. First-Parent

By default, `git show <merge-commit>` displays a **combined diff** (`--cc`). A combined diff **omits every file where the merge commit's content matches at least one parent**. It shows only files where the merge result differs from *both* parents simultaneously (typically manual conflict resolutions).

This behavior creates a common blind spot: running `git show <merge-commit>` often prints no diff at all, leading engineers to assume a merge was empty or trivial.

To see what a merge actually brought into a branch:

```bash
# Diff the merge commit against its first parent (the target branch before the merge)
git show --first-parent --stat <merge-sha>

# Alternatively, diff against each parent separately
git show -m --stat <merge-sha>
```

> [!IMPORTANT]
> When investigating a regression introduced by a merge commit, use `git show --first-parent <merge-sha>` to inspect all changes brought in from the merged branch, and `git show <merge-sha>` (default `--cc`) specifically to audit how conflicts—or "evil merge" manual edits—were resolved.
