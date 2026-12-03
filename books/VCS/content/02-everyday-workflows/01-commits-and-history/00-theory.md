---
title: Theory
---

# Theory: A Commit is Immutable; Messages are for Humans and Machines

Every Git commit is a content-addressed, immutable snapshot in a Merkle Directed Acyclic Graph (DAG). Once written to `.git/objects/`, a commit object's bytes cannot be altered without changing its cryptographic hash—and because every descendant commit hashes its parent's ID, altering any historical commit produces an entirely new chain of commit IDs.

## Immutability and Content Addressing

A commit object stores five fields:

1. `tree`: the hash of the root directory snapshot at that point in time.
2. `parent` (zero or more): the hash(es) of preceding commit(s).
3. `author`: name, email, and Unix timestamp + timezone of the person who wrote the change.
4. `committer`: name, email, and Unix timestamp + timezone of the person (or bot) who recorded the commit object.
5. Commit message: free-form UTF-8 text (subject, blank line, body, and optional trailers).

Because Git hashes all five fields together (SHA-1 by default, or SHA-256 in `objectFormat=sha256` repositories), two critical consequences follow:

- **Snapshots, not diffs**: A commit does not store a patch against its parent; it points to a complete `tree` object. Diffs are computed dynamically at read time by comparing two trees.
- **"Editing" history means replacing it**: Commands like `git commit --amend`, `git rebase`, and `git cherry-pick` never mutate an existing commit object. They construct a *new* commit object with a new hash and move the branch pointer to it, leaving the original commit unreachable (until garbage collection expires the reflog).

```text
Before --amend:   A ◀── B ◀── C (main)

After --amend:    A ◀── B ◀── C   (orphaned, still in reflog)
                         ▲
                         └── C' (main)
```

> [!IMPORTANT]
> Because rewriting a commit replaces its hash, any collaborator or CI system holding a branch or tag based on `C` will diverge from `C'`. Rewrite commits freely while they exist only in your local clone or an unmerged feature branch; avoid rewriting shared `main` history.

## Dual Audience: Humans and Machines

A commit message is permanent engineering documentation attached directly to the code it explains. Unlike pull-request descriptions—which live in a forge database (GitHub, GitLab) and disappear if you migrate hosts or inspect `git blame` offline—commit messages travel inside every clone.

### What Humans Need

Code and diffs already show *what* changed. Six months later during an incident, an engineer running `git log -S` or `git blame` needs to know:

- **Why** the change was made (constraints, bug root cause, rejected alternatives).
- **What invariants or assumptions** the change relies on.
- **What side effects or operational steps** accompany the change (migrations, config flags, rollback caveats).

### What Machines Need

Modern CI/CD pipelines parse commit messages directly to automate release engineering:

- **Semantic Versioning & Changelogs**: Tools like `release-please`, `semantic-release`, and `git-cliff` inspect [Conventional Commits](02-conventional-commits.md) prefixes (`feat:`, `fix:`, `BREAKING CHANGE:`) to bump `major.minor.patch` versions and group release notes.
- **Audit Trails & Provenance**: Structured Git trailers (`Signed-off-by:`, `Co-authored-by:`, `Reviewed-by:`, `Refs:`) link commits to issue trackers, reviewers, and Developer Certificate of Origin (DCO) attestations. See [Trailers and Mailmap](08-trailers-and-mailmap.md).
- **Automated Cherry-Picks & Bisects**: Clear, atomic commits (one logical change per commit) allow `git bisect` to isolate regressions to a single change and `git revert` or `git cherry-pick` to apply or undo a fix cleanly without untangling unrelated edits.

## Atomic Commits as a Design Discipline

An atomic commit represents one coherent, self-contained change that compiles and passes tests on its own:

- Mixing a whitespace reformat, a dependency bump, and a bug fix into one commit breaks `git bisect` and makes `git revert` dangerous.
- Splitting a single logical change into half-broken "WIP" commits on `main` leaves non-compiling states in history. Use interactive staging (`git add -p`) to separate concerns before committing, and squash or fixup WIP commits before merging.

## Failure Modes of Poor Commit Hygiene

| Anti-Pattern | Operational Impact | Better Practice |
| :--- | :--- | :--- |
| Generic subjects (`fix bug`, `wip`, `updates`) | `git log --oneline` becomes unreadable; automated changelogs are useless | Use imperative, specific subjects (`fix(auth): reject expired JWTs`) |
| Bundled unrelated changes | `git revert` removes needed code alongside the bug; `git bisect` blames the wrong subsystem | Split staged hunks into atomic commits via `git add -p` |
| Amending or rebasing shared `main` | Collaborators face divergent histories and forced merges | Only rewrite unpushed commits or personal feature branches |
| Relying solely on PR descriptions | Context is lost offline or outside the forge UI | Put the *why* and key links in the commit body and trailers |
