---
title: Conventional Commits
---

# Commit Messages That Matter: Conventional Commits

Conventional Commits (`v1.0.0`) is a lightweight specification layered on top of standard Git commit messages. It gives commits a machine-readable header so automated tools can infer Semantic Versioning bumps, generate changelogs, and enforce commit hygiene in CI without custom regexes per repository.

## Specification Syntax

A Conventional Commit message follows this structure:

```text
<type>[optional (<scope>)][optional !]: <description>

[optional body]

[optional footer(s)]
```

Example:

```text
feat(auth)!: require PKCE for all OAuth2 authorization code flows

Public and confidential clients must now include code_challenge and
code_challenge_method=S256 on /oauth/authorize requests.

BREAKING CHANGE: requests without code_challenge now return HTTP 400.
Refs: #892
```

### Standard Types and SemVer Mapping

| Type | Meaning | SemVer Bump |
| :--- | :--- | :--- |
| `feat` | Introduces a new user-facing feature or API capability | `MINOR` (`0.x.0`) |
| `fix` | Patches a bug in existing behavior | `PATCH` (`0.0.x`) |
| `refactor` | Restructures code without changing external behavior | None |
| `perf` | Improves performance without changing API semantics | None (or `PATCH` per team policy) |
| `docs` | Documentation-only changes | None |
| `test` | Adds or updates tests without touching production code | None |
| `build` | Changes build system, packager, or external dependencies | None |
| `ci` | Changes CI/CD workflow files or runner scripts | None |
| `chore` | Maintenance tasks (gitignore, tooling configs, release bumps) | None |
| `revert` | Reverts a previous commit | Depends on reverted commit |

### Breaking Changes

A breaking API or behavioral change triggers a `MAJOR` (`x.0.0`) bump and can be signaled in two ways (or both together for maximum visibility):

1. Append `!` immediately before the colon: `feat!: drop support for Node 18` or `refactor(api)!: rename userId to accountId`.
2. Add a `BREAKING CHANGE:` (or `BREAKING-CHANGE:`) footer at the bottom of the commit message explaining the migration path.

> [!IMPORTANT]
> Only `BREAKING CHANGE` (uppercase, with a space or hyphen) is recognized by the specification as a breaking-change footer. Lowercase `breaking change:` will be ignored by SemVer release bots.

## Writing Effective Descriptions and Scopes

- **Scope**: A short noun in parentheses naming the affected module, package, or subsystem (`feat(billing):`, `fix(cli):`, `ci(release):`). Keep scopes consistent across the repo rather than inventing ad-hoc names per commit.
- **Imperative mood**: Write the description as a command completing *"If applied, this commit will..."*: `add rate limiter`, `fix nil dereference`, `remove deprecated flag`—not `added`, `fixes`, or `fixing`.
- **No trailing period** and keep the full header line under **72 characters** so `git log --oneline` and forge UIs do not truncate it.

## Enforcing Conventional Commits in Practice

### Local Validation with a `commit-msg` Hook

You can validate commit messages locally before they are ever created using a `.git/hooks/commit-msg` script or a hook manager like `lefthook` / `pre-commit` with `commitlint`:

```bash
#!/usr/bin/env bash
set -euo pipefail

msg_file="$1"
first_line="$(head -n 1 "$msg_file")"

# Allow Git-generated merge/revert/fixup commits to pass
if [[ "$first_line" =~ ^(Merge|Revert|fixup!|squash!) ]]; then
  exit 0
fi

pattern='^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)(\([a-z0-9._-]+\))?!?: .{1,72}$'
if [[ ! "$first_line" =~ $pattern ]]; then
  echo "ERROR: Commit subject does not match Conventional Commits format:" >&2
  echo "  $first_line" >&2
  echo "Expected: <type>(<scope>): <imperative description>" >&2
  exit 1
fi
```

### CI Enforcement on Pull Requests

Local hooks are optional and can be bypassed with `--no-verify`. Production teams enforce Conventional Commits in CI—either on every commit in a branch (when preserving linear history via rebase/fast-forward) or on the **PR title** (when using Squash and Merge on GitHub/GitLab).

> [!TIP]
> If your team uses **Squash and Merge**, enforcing Conventional Commits on the PR title (using an action like `amannn/action-semantic-pull-request`) lets developers commit fast, informal checkpoints on feature branches while guaranteeing clean Conventional Commits on `main`.

## Automated Changelog Generation

With Conventional Commits on `main`, tools like `git-cliff` or `release-please` generate structured release notes directly from Git history:

```bash
# Preview unreleased changelog entries with git-cliff
git cliff --unreleased
```

```markdown
## [Unreleased]

### Features
- *(auth)* require PKCE for all OAuth2 authorization code flows

### Bug Fixes
- *(cache)* bound LRU eviction to configured max bytes
```

## Common Pitfalls

| Pitfall | Why It Breaks Tooling | Fix |
| :--- | :--- | :--- |
| Using `feat` for internal refactors | Inflates `MINOR` version bumps and clutters user-facing changelogs | Use `refactor:` or `chore:` for non-user-facing work |
| Capitalizing or ending subject with `.` | Fails strict `commitlint` rules (`subject-case`, `subject-full-stop`) | Keep description lowercase after `: ` with no period |
| Putting multiple unrelated types in one commit | Forces an arbitrary `feat` or `fix` label over mixed changes | Split into separate atomic commits before merging |
| Forgetting `!` or `BREAKING CHANGE:` | Automated release cuts a `MINOR` or `PATCH` release with breaking changes | Always mark breaking changes explicitly in header and footer |
