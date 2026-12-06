---
title: Theory
---

# Theory: The Change is the Object, Not the Branch

Branch-based forges (GitHub, GitLab, Bitbucket) model a code review as a **pull request**: a mutable pointer comparing a source branch of *N* commits against a target branch. Gerrit rejects that abstraction. In Gerrit, **a single commit is the unit of review, testing, and submission**. Every commit pushed for review becomes an addressable **Change** object, versioned across iterative **Patch Sets**, and stored outside the normal branch namespace.

## Why Branch-Based Review Breaks at Scale

In a standard pull request workflow, responding to review feedback creates friction between two goals:

1. **Preserving review context:** Reviewers want to see only what changed since they last looked. If the author runs `git commit --amend` or `git rebase -i` and force-pushes the PR branch, many branch-based UIs struggle to diff across rewritten history, so teams resort to appending `"fix typo"` and `"address review comments"` commits.
2. **Keeping `main` clean:** Appending fixup commits pollutes history unless the platform squashes the entire PR at merge time—which destroys intentional multi-commit structure when a feature logically spans several independent, bisectable steps.

Gerrit resolves this tension by separating **what a change is** (a logical `Change-Id`) from **which commit currently implements it** (Patch Set 1, Patch Set 2, Patch Set 3).

## The `refs/for/<branch>` Protocol Trick

A Gerrit server runs JGit instead of standard `git-receive-pack`. Developers never push directly to `refs/heads/main` (that permission is revoked for normal users). Instead, they push to a virtual ref namespace:

```bash
git push origin HEAD:refs/for/main
```

When JGit receives a push to `refs/for/main`:

1. It parses every commit in the pushed range that is not yet reachable from `refs/heads/main`.
2. It inspects each commit's `Change-Id` footer (for example, `Change-Id: I8473b95934b5732ac55d26311a706c26a99b84d2`).
3. If no Change with that `(project, target-branch, Change-Id)` exists, Gerrit allocates a sequential Change number (say `4821`) and stores the commit under `refs/changes/21/4821/1` (Patch Set 1).
4. If Change `4821` already exists, Gerrit stores the amended commit as `refs/changes/21/4821/2` (Patch Set 2) and leaves `refs/changes/21/4821/1` intact so reviewers can diff `PS1..PS2` directly.
5. `refs/heads/main` does not move until the Change satisfies all submit requirements and is explicitly submitted.

```text
Local branch:  A ── B ── C   (git push origin HEAD:refs/for/main)
                         │
                         ▼
Gerrit refs:
  refs/heads/main        ──▶  (unchanged until Submit)
  refs/changes/01/101/1  ──▶  A   (Change 101, Patch Set 1)
  refs/changes/02/102/1  ──▶  B   (Change 102, Patch Set 1, parent: 101)
  refs/changes/03/103/1  ──▶  C   (Change 103, Patch Set 1, parent: 102)
```

## Stacked Changes and Relation Chains

Because every commit in a local branch receives its own Change number, pushing a three-commit feature branch `A -> B -> C` to `refs/for/main` automatically creates a **Relation Chain** of three linked Changes:

- **Independent review:** One reviewer can approve `A` (database schema), while another reviews `B` (API handler) and `C` (CLI client).
- **Independent patchset updates:** If `B` needs a fix, the author amends `B` via `git rebase -i`, rebases `C` on top, and pushes `HEAD:refs/for/main`. Gerrit creates `PS2` on `102` and `PS2` on `103` while leaving `101` untouched.
- **Ordered submission:** Gerrit's dependency graph prevents `C` from landing on `main` before its parent `B` is submitted, eliminating broken intermediate states.

## NoteDb: Storing Review State Inside Git

Historically, Gerrit stored reviews, votes, and inline comments in an external SQL database. Since Gerrit 3.0, **NoteDb** is the sole metadata backend: all review state lives inside the repository's own Git object database on dedicated meta-refs:

- **`refs/changes/21/4821/meta`:** An orphan Git branch whose commits record every Patch Set upload, reviewer vote (`Code-Review+2`), inline comment, and status transition (`NEW` → `MERGED`).
- **`refs/meta/config`:** Stores `project.config` (submit requirements, access control lists, label definitions) and `groups` inside Git itself.

Because NoteDb stores everything as Git objects and refs, backing up or replicating a Gerrit repository's Git directory replicates both source code and complete review history atomically.

## Foundational Failure Modes

| Failure Mode | Cause | Result |
| :--- | :--- | :--- |
| **Bypassing review** | Pushing to `HEAD:refs/heads/main` when direct push ACL is accidentally granted | Commit lands on `main` with no Change object, no CI gate, and no review trail |
| **Duplicate Changes on amend** | `commit-msg` Git hook not installed locally, so commit lacks `Change-Id` | Every `git commit --amend` push fails or creates a brand-new Change instead of `PS2` |
| **Broken stack parent** | Amending commit `B` in a stack `A-B-C` and pushing `B` alone without rebasing `C` | `C` still points to `B (PS1)` and cannot merge cleanly until rebased onto `B (PS2)` |
| **Lost history on manual merge** | Using `Cherry Pick` submit strategy when `Rebase Always` was expected | Parent-child commit linkage changes on `main`; local branches diverge on next `git pull --rebase` |
