---
title: Reading a Commit with git show
---

# Reading a Commit with git show

`git show` is Git's general-purpose object inspector. Given a commit hash, branch, or tag, it prints the commit metadata, message, and diff against its parent. Given a tree or blob specification, it prints directory listings or raw file contents at that exact revision—making it essential for code review, incident triage, and inspecting historical state without checking out files.

## Inspecting Commits and Header Metadata

By default, `git show <rev>` (or `git show` with no arguments, which defaults to `HEAD`) displays the author, date, commit message, and full patch:

```bash
git show HEAD
```

To see both `Author`/`AuthorDate` and `Commit`/`CommitDate`—critical when debugging rebased, cherry-picked, or bot-committed changes—use `--format=fuller`:

```bash
git show --format=fuller --stat HEAD
```

```text
commit 9f3c1a2d4e... (HEAD -> main)
Author:     desk-bot <bot@noreply.example.com>
AuthorDate: Thu Dec 3 14:12:08 2026 +0530
Commit:     Kanthi N <kanthi@example.com>
CommitDate: Thu Dec 3 14:25:41 2026 +0530

    fix(cache): bound LRU entry count

 1 file changed, 14 insertions(+), 2 deletions(-)
```

## Essential Flags for Focused Reading

Large commits quickly flood the terminal. Pair `git show` with summary, whitespace, and pathspec flags to isolate what matters:

| Flag | Purpose | Example |
| :--- | :--- | :--- |
| `--stat` | Show file change summary instead of full patch | `git show --stat HEAD~2` |
| `--name-status` | Print only `A`/`M`/`D`/`R` status and file paths | `git show --name-status v1.4.0` |
| `-s` / `--no-patch` | Print only header and commit message, no diff | `git show -s --format=%B HEAD` |
| `-w` / `--ignore-all-space` | Hide indentation-only changes in the diff | `git show -w a1b2c3d` |
| `--word-diff` | Highlight inline word changes instead of whole lines | `git show --word-diff docs/api.md` |
| `--color-moved` | Distinctly color code blocks moved without modification | `git show --color-moved HEAD` |
| `-- <path>` | Restrict the diff to specific files or directories | `git show a1b2c3d -- src/auth/` |

## Reading Merge Commits (`--cc` vs. `--first-parent` vs. `-m`)

Running `git show <merge-sha>` often surprises engineers by printing **no diff at all**, even though the pull request changed dozens of files.

By default, `git show` renders merge commits in **combined diff** format (`--cc`). A combined diff shows only hunks where the merge result differs from **all** parents—meaning it only displays lines modified during conflict resolution. Files merged cleanly from the feature branch match the second parent identically, so `--cc` hides them.

To see what a merge commit actually introduced onto `main`:

```bash
# Show the net diff between main before the merge (parent 1) and the merge result
git show --first-parent <merge-sha>

# Alternatively, diff the merge against each parent separately
git show -m --stat <merge-sha>
```

> [!TIP]
> When auditing production merges on `main`, `git show --first-parent --stat <merge-sha>` gives the exact pull-request diff summary that landed on the mainline.

## Inspecting Tags, Trees, and Blobs

`git show` handles every Git object type, not just commits:

- **Annotated tags**: Displays tagger identity, date, tag message, GPG/SSH signature status, and the tagged commit's diff:

```bash
git show v2.1.0
```

- **Trees**: Lists directory entries at a specific revision:

```bash
git show main:src/
```

- **Blobs**: Prints the exact contents of a file at any historical revision directly to stdout without modifying your working tree:

```bash
# Read config.yaml as it existed 3 commits ago
git show HEAD~3:config.yaml

# Recover a deleted file into the working tree by redirecting stdout
git show a1b2c3d:scripts/migrate.sh > scripts/migrate.sh
```

> [!NOTE]
> `git show <rev>:<path>` reads the raw blob stored in Git's object database. If the repository uses `.gitattributes` smudge filters (such as Git LFS pointers), `git show` prints the pointer file unless you use `git cat-file --filters <rev>:<path>`.

## Failure Modes

### Ambiguous Revision vs. File Path

If a branch and a directory share the same name (for example `deploy`), `git show deploy` interprets `deploy` as the branch. Always separate pathspecs with `--`:

```bash
git show HEAD -- deploy/
```

### Misinterpreting Empty Diffs on Merge Commits

Assuming a merge commit "did nothing" because `git show <merge-sha>` outputs only the commit message is a classic triage mistake. Always pass `--first-parent` or `-m` when inspecting merge commits.

### Relative Paths in `git show <rev>:<path>`

`git show HEAD:config.yaml` resolves `config.yaml` from the **repository root**, even if your shell is currently inside `services/api/`. Use `./` (`git show HEAD:./config.yaml`) to resolve relative to your current working directory.

For controlling how `git show` computes line-by-line diffs, see [Git Diff Algorithms — myers, patience, histogram](10-diff-algorithms-myers-patience-histogram.md).
