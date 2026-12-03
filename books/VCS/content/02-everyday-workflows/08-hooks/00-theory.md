---
title: Theory
---

# Theory: Hooks are Local Policy; the Server is Real Policy

Git hooks are executable scripts that Git invokes at specific lifecycle points—before creating a commit, before pushing refs, or when a server receives objects. Because hooks execute in different trust boundaries, engineering teams separate **local ergonomics** (client-side hooks) from **enforced policy** (server-side hooks and CI/CD rulesets).

## Why Client-Side Hooks Cannot Enforce Policy

Client-side hooks live inside `.git/hooks/` (or a configured `core.hooksPath`) on a developer's workstation. Three properties make them strictly advisory:

1. **Not cloned by default**: `git clone` copies objects and refs, never `.git/hooks/`. A developer who does not run an installer or configure `core.hooksPath` has zero local hooks active.
2. **Trivially bypassed**: Any user can skip `pre-commit` and `commit-msg` with `git commit --no-verify` (`-n`), skip `pre-push` with `git push --no-verify`, or override `GIT_CONFIG_PARAMETERS` / `core.hooksPath=/dev/null`.
3. **Full local control**: The user owns the local filesystem and can edit or delete any script in `.git/hooks/`.

> [!IMPORTANT]
> Never rely on client-side hooks to block secrets, enforce code review, or guarantee test passage. Treat client-side hooks as fast local feedback that saves a round-trip to CI, and enforce every non-negotiable rule on the server.

## Where Real Policy Lives

Authoritative policy executes in an environment the committer cannot modify or bypass:

| Layer | Trust Boundary | Examples |
| :--- | :--- | :--- |
| **Client-side hooks** | Developer workstation (bypassable) | Formatters, fast linters, secret pre-scans, commit-message linting |
| **Server-side hooks** | Bare remote / Git server (`pre-receive`, `update`) | Rejecting unsigned commits, blocking oversized blobs, enforcing ref naming |
| **Platform rulesets & CI** | Hosted Git platform (GitHub, GitLab, Gitea) | Branch protection, required status checks, `CODEOWNERS` approvals, signed provenance |

In 2025–2026 production workflows, hosted platforms rarely allow arbitrary custom `pre-receive` shell scripts on multi-tenant SaaS tiers; instead, repository **rulesets**, **merge queues**, and **required CI workflows** serve as the server-side enforcement layer. Self-hosted Git servers (GitLab Self-Managed, Gitea, Forgejo, bare SSH remotes) still use `pre-receive` and `update` hooks directly.

## Execution Contract

Regardless of whether a hook runs on the client or server, Git follows a simple process contract:

- **Executable bit required**: The hook file must have executable permissions (`chmod +x`), and its filename must match the exact hook name with no extension (`.sample` files in `.git/hooks/` are ignored).
- **Exit status**: Exit code `0` allows the Git operation to proceed. Any non-zero exit code aborts the operation immediately.
- **Streams**: `stdout` and `stderr` are forwarded to the user's terminal (or back over the SSH/HTTP sideband channel for server-side hooks).
- **Environment & working directory**:
  - Client hooks for `commit` and `push` run in the root of the working tree with `GIT_DIR`, `GIT_INDEX_FILE`, and author/committer variables set when relevant.
  - Server hooks run inside the **bare repository** (`GIT_DIR=.`) with no working tree—inspecting file contents requires `git show` or `git diff-tree`, never filesystem reads.

## Designing Effective Two-Tier Automation

The most common reason teams abandon local hooks is latency. A `pre-commit` hook that takes 30 seconds to run a full test suite trains developers to pass `--no-verify` on every commit.

A resilient two-tier design splits checks by latency:

1. **Local (`< 2 seconds`)**: Run incremental formatting, syntax checks, and fast secret detection only on **staged** files.
2. **Server / CI (`minutes`)**: Run the full test suite, integration tests, dependency vulnerability scans, and branch-protection checks on every pull request and push.

## Failure Modes

### Mutating Working-Tree Files During `pre-commit`

If a `pre-commit` auto-formatter rewrites a file on disk when the developer only staged half of that file via `git add -p`, running `git add <file>` inside the hook accidentally stages the unstaged edits too. Conversely, not running `git add` leaves the formatted change out of the commit. Modern hook managers (`pre-commit`, `lefthook`) stash unstaged hunks before running hooks, or teams run formatters in check-only mode locally.

### Assuming `HOME` or `PATH` Matches Interactive Shells

GUI Git clients, IDEs, and systemd-launched editors often invoke Git without loading `~/.zshrc` or `~/.bashrc`. Hooks that call tools installed via `mise`, `asdf`, `nix`, or `nvm` fail with `command not found` unless the hook or wrapper resolves tool paths explicitly.
