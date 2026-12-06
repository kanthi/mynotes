---
title: When Gerrit Is the Right Choice
---

# When Gerrit Is the Right Choice

Choosing Gerrit over a branch-and-pull-request forge such as GitHub, GitLab, or Forgejo is an architectural decision about your unit of review, merge discipline, and operational footprint. Gerrit optimizes for **atomic, bisectable commits** and **cross-repository gatekeeping**, at the cost of higher onboarding friction for contributors accustomed to pull requests.

## Where Gerrit Excels

### 1. Multi-Repository Ecosystems and Cross-Repo Topics

In large hardware, embedded, or platform engineering organizations (such as AOSP, ChromiumOS, or OpenStack), a single feature often spans three to ten independent Git repositories. In PR-based forges, coordinating merges across repositories requires manual timing or custom bots.

Gerrit solves this natively with **topics** and `submitWholeTopic`:
- Developers push changes in `repo-a`, `repo-b`, and `repo-c` with `%topic=abi-v4`.
- CI (such as Zuul or Buildbucket) checks out all changes sharing `topic=abi-v4` together and tests them as an integrated unit.
- Clicking **Submit Whole Topic** lands all changes across all repositories atomically once every change passes its submit requirements.

### 2. High-Throughput Trunk-Based Development

Teams practicing strict trunk-based development with dozens of merges per hour suffer from constant branch drift in PR workflows. Gerrit's patch-set model keeps every change as a single commit (or a clean relation chain) directly targeting `main`. Combined with `Rebase If Necessary` or an external merge queue, `main` remains linear, clean, and `git bisect`-friendly without requiring squash-and-merge to hide messy WIP commits.

### 3. Fine-Grained Path and Ref Access Controls

Gerrit's `refs/meta/config` ACL system supports inheritance across project hierarchies (`All-Projects` -> `Team-Projects` -> `my-service`) and per-ref permissions down to regexes on branch names. Enterprises with strict regulatory boundaries use Gerrit to:
- Restrict read access to specific security or unreleased hardware branches within the same repository.
- Delegate `Code-Review+2` or `Submit` rights only to `Non-Interactive Users` (so humans cannot bypass CI).
- Audit every review vote and permission change in NoteDb's immutable Git commit log.

## Where Gerrit Is a Poor Fit

- **Open-source projects seeking casual external contributors**: Requiring contributors to install a `commit-msg` hook, push to `refs/for/main`, and use `git commit --amend` instead of clicking "Fork & Open Pull Request" creates a measurable drop-off in drive-by contributions.
- **Teams wanting an all-in-one DevOps suite**: Gerrit focuses strictly on code review and Git hosting. It does not ship an integrated issue tracker, container registry, package feed, or built-in CI runner; you must integrate external tools such as Jira, Bugzilla, Jenkins, or Zuul.
- **Small teams without JVM/Git operations capacity**: Running Gerrit in production requires managing JVM memory, NoteDb packfile GC, Lucene/OpenSearch reindexing, and plugin upgrades. A managed SaaS forge or lightweight single-binary forge is far cheaper to operate for a 10-person team.

## Platform Comparison

| Dimension | Gerrit | GitHub / GitLab / Forgejo | SourceHut |
| :--- | :--- | :--- | :--- |
| Primary unit of review | Individual commit (`Change-Id` patch set) | Branch diff (Pull / Merge Request) | Email patch series (`git send-email`) |
| Stacked diffs | Native relation chains | Third-party tools (Graphite, `ghstack`) or manual | Native patch series (`[PATCH 1/N]`) |
| Cross-repo atomic submit | Native (`submitWholeTopic`) | Not native | Not native |
| Access control granularity | Per-ref regex + inherited project hierarchy + `OWNERS` | Repo / branch protection + CODEOWNERS | Repo-level SSH/ACL |
| Built-in CI / Issue tracker | None (integrates external CI) | Built-in | Built-in (`builds.sr.ht`, `todo.sr.ht`) |
| Metadata storage | NoteDb (Git refs inside repo) | Relational database (PostgreSQL) | Relational database + Maildir |

## Migration Considerations

### Adopting Gerrit from a PR Forge

Plan for a 2–4 week developer onboarding window:
1. Automate `commit-msg` hook installation in your repository bootstrap scripts or global `init.templateDir`.
2. Configure `git config remote.origin.push HEAD:refs/for/main` in developer setup tooling to eliminate accidental `refs/heads/main` pushes.
3. Map existing `CODEOWNERS` files to Gerrit's `code-owners` `OWNERS` format and translate branch protection rules into `submit-requirement` blocks in `All-Projects`.

### Leaving Gerrit for a PR Forge

Standard `git push --mirror` transfers branches and tags, but **drops all Gerrit review history** unless you explicitly archive `refs/changes/*` as well. Because `Change-Id` trailers remain in commit messages, historical commits stay traceable if you keep a read-only Gerrit archive or export NoteDb JSON records alongside your migration.
