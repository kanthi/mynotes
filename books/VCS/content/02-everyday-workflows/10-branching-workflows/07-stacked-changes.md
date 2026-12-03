---
title: 'Stacked Changes: Stacked Pull Requests on GitHub'
---

# Stacked Changes: Stacked Pull Requests on GitHub

Large features reviewed as a single 2,000-line pull request stall code review, hide subtle bugs, and create painful merge conflicts. Splitting that work into sequential, dependent branches—a **stack**—keeps each PR under 300 lines while letting you continue building on top of unmerged code.

## How a Branch Stack Works

In a standard feature-branch workflow, every branch forks directly from `main`. In a stacked workflow, each branch forks from the previous branch in the sequence, and its pull request targets that parent branch instead of `main`.

```text
main (A)
 └── feat/01-schema (B)          ──► PR #101 (base: main)
      └── feat/02-api (C)        ──► PR #102 (base: feat/01-schema)
           └── feat/03-ui (D)    ──► PR #103 (base: feat/02-api)
```

Because `PR #102` sets its base branch to `feat/01-schema`, GitHub displays only commit `C` in the diff—not `B`. Reviewers can approve `PR #101` while you are already writing tests in `feat/03-ui`.

> [!NOTE]
> A stack is just a linear chain of Git branches whose commits build on one another. Git itself has no separate "stack" object; the structure exists in branch parent-child relationships and PR base settings.

## Managing Stacks with `git rebase --update-refs`

Before Git 2.38, amending a commit in `feat/01-schema` forced you to manually rebase every downstream branch one by one with `git rebase --onto`. Modern Git eliminates that bookkeeping with `--update-refs`.

When you enable `rebase.updateRefs`, rebasing the top branch of a stack automatically rewrites every intermediate branch pointer that points to a rebased commit.

### Enable `--update-refs` Globally

```bash
git config --global rebase.updateRefs true
```

### Build and Edit a Three-Branch Stack

The following runnable example initializes a local repository, creates a three-layer stack, amends the bottom layer, and updates all downstream branches in a single rebase.

```bash
mkdir stack-demo && cd stack-demo
git init -b main
echo "core" > app.txt && git add app.txt && git commit -m "init: core"

# Layer 1: schema
git checkout -b feat/01-schema
echo "schema v1" > schema.sql && git add schema.sql && git commit -m "feat: add schema"

# Layer 2: api
git checkout -b feat/02-api
echo "handler" > api.go && git add api.go && git commit -m "feat: add api handler"

# Layer 3: ui
git checkout -b feat/03-ui
echo "button" > ui.tsx && git add ui.tsx && git commit -m "feat: add ui button"
```

Suppose a reviewer requests a change on `feat/01-schema` while your `HEAD` is still on `feat/03-ui`. Instead of checking out `feat/01-schema`, create a fixup commit targeting that commit from the top of the stack, then run an interactive autosquash rebase:

```bash
# Find the SHA of the schema commit
SCHEMA_SHA=$(git rev-parse feat/01-schema)

# Make the fix while staying on feat/03-ui (or edit the file directly)
echo "schema v2 (indexed)" > schema.sql
git add schema.sql
git commit --fixup="$SCHEMA_SHA"

# Rebase the entire stack from main; --update-refs moves feat/01-schema and feat/02-api
GIT_SEQUENCE_EDITOR=: git rebase -i --autosquash --update-refs main
```

Verify that all three branches now form a clean linear history with no orphaned commits:

```bash
git log --oneline --decorate --graph main..feat/03-ui
```

```text
* 9f3c2a1 (HEAD -> feat/03-ui) feat: add ui button
* 4b81e09 (feat/02-api) feat: add api handler
* 1d7a552 (feat/01-schema) feat: add schema
```

> [!TIP]
> Setting `GIT_SEQUENCE_EDITOR=:` runs `git rebase -i --autosquash` non-interactively, folding all `fixup!` and `squash!` commits into their targets without opening an editor.

## Opening and Updating Stacked PRs on GitHub

Use the GitHub CLI (`gh`) to push each branch and set the explicit `--base` for each PR:

```bash
git push -u origin feat/01-schema feat/02-api feat/03-ui

gh pr create --head feat/01-schema --base main           --title "1/3: Database schema"
gh pr create --head feat/02-api    --base feat/01-schema --title "2/3: API handler"
gh pr create --head feat/03-ui     --base feat/02-api    --title "3/3: UI button"
```

After rebasing locally, all rebased branches have diverged from their remote counterparts. Force-push them safely with `--force-with-lease`:

```bash
git push --force-with-lease origin feat/01-schema feat/02-api feat/03-ui
```

> [!WARNING]
> Always use `--force-with-lease` rather than `--force`. If a collaborator pushed a review fix to `feat/02-api` on GitHub, `--force-with-lease` aborts the push instead of silently overwriting their commit.

## Landing a Stack on GitHub

Merging a stack bottom-up (`PR #101` -> `PR #102` -> `PR #103`) requires handling two GitHub behaviors: **branch deletion** and **squash-merge SHA rewriting**.

### Retargeting Before Deleting the Parent Branch

If `PR #101` is merged and GitHub automatically deletes `feat/01-schema`, GitHub can automatically retarget `PR #102` to `main`—**only if** the repository setting "Automatically delete head branches" is enabled or you retarget `PR #102` manually first. In repositories without auto-retargeting, deleting a PR's base branch immediately closes dependent PRs.

Before or immediately after merging `PR #101`:

```bash
gh pr edit 102 --base main
```

### Handling Squash-Merges

If your repository uses **Squash and merge** on GitHub, merging `PR #101` creates a brand-new commit `B'` on `main` whose SHA differs from `B` (`feat/01-schema`). Because `feat/02-api` still has `B` in its ancestry, a plain `git rebase main` from `feat/02-api` may trigger duplicate-change conflicts between `B` and `B'`.

Use `--onto` to transplant only the commits after the old parent onto the updated `main`:

```bash
git fetch origin main
git rebase --onto origin/main feat/01-schema feat/03-ui --update-refs
git push --force-with-lease origin feat/02-api feat/03-ui
```

If you use GitHub Merge Queues, stack landing works best when each PR is added to the queue only after its parent has cleared the queue, or when managed by a stack-aware tool.

## Stack Automation Tools (2025–2026)

Manual `gh pr edit` and `--onto` rebases work well for 2–3 PRs, but larger stacks benefit from dedicated tooling:

| Tool | Model | Best Fit |
| :--- | :--- | :--- |
| Native Git (`--update-refs`) + `gh` | Standard Git branches | Teams avoiding extra dependencies; 2–4 PR stacks |
| **Graphite (`gt`)** | Git branches + metadata refs | GitHub-heavy teams wanting one-command submit, restack, and merge |
| **`git-branchless`** | Anonymous commits + smartlog | Local-first workflows with `git move` and `git submit` |
| **`spr` / `ghstack`** | One commit = one PR | Single-branch commit stacks synced to synthetic GitHub PR branches |
| **Jujutsu (`jj`)** | Change IDs + auto-rebasing bookmarks | Engineers wanting conflict-tolerant automatic restacking without manual rebase commands |

## Failure Modes and Recovery

- **Squash-merge conflicts on child PRs**: Caused by running `git rebase main` instead of `git rebase --onto origin/main <old-parent>` after the parent PR was squash-merged. Recover with `git rebase --abort` followed by `--onto` skipping the already-landed parent commits.
- **Dependent PRs closed unexpectedly**: Caused by deleting the parent branch before retargeting the child PR's base to `main`. Reopen the PR after changing its base branch to `main` in the GitHub UI or via `gh pr edit <num> --base main`.
- **Lost intermediate branch during rebase**: If you forgot `--update-refs` and rebased only the top branch, intermediate branches still point to pre-rebase commits. Recover by resetting each intermediate branch to its corresponding commit in the rebased chain (`git branch -f feat/02-api <new-sha>`).
- **CI waste on every restack**: Pushing 5 restacked branches simultaneously triggers 5 full CI runs. Mark downstream PRs as drafts (`gh pr create --draft`) until the parent layer is approved, or configure CI to skip redundant runs on stacked base branches.
