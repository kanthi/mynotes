---
title: "--no-verify"
---

# --no-verify

`--no-verify` (short form `-n` on `git commit`) tells Git to skip client-side verification hooks for that single command. It exists as an escape hatch when a local check is broken, unavailable offline, or too slow for an intermediate checkpoint commit—not as a way to bypass repository policy.

## What `--no-verify` Skips—and What It Does Not

A common misconception is that `--no-verify` disables all hooks. In reality, Git only bypasses specific validation hooks:

| Command | Hooks skipped by `--no-verify` | Hooks that still run |
|---------|--------------------------------|----------------------|
| `git commit --no-verify` (`-n`) | `pre-commit`, `commit-msg` | `prepare-commit-msg`, `post-commit` |
| `git merge --no-verify` | `pre-merge-commit`, `commit-msg` | `prepare-commit-msg`, `post-merge` |
| `git push --no-verify` | `pre-push` | Server-side `pre-receive`, `update`, `post-receive` |
| `git rebase --no-verify` | `pre-rebase` | `post-rewrite`, `post-checkout` |

> [!CAUTION]
> `git push --no-verify` skips your local `pre-push` hook—including any local test suite or large-file guard—but it **never** bypasses server-side `pre-receive` hooks or CI branch protection rules. Anything pushed with `--no-verify` is still evaluated by the remote forge.

## Legitimate Uses vs. Anti-Patterns

### When `--no-verify` Is Appropriate

- **Private WIP checkpoints**: Saving work-in-progress on a local feature branch before switching machines or rebasing, with the intent to squash and clean up before pushing.
- **Broken local tooling**: A system library upgrade broke a local linter binary, and you need to commit a fix on a branch where CI will still validate the code.
- **Emergency hotfix commits**: Documenting an incident fix locally while an external dependency or credential service required by a local hook is unreachable.

### When `--no-verify` Becomes an Anti-Pattern

- **Habitual use on every commit**: If developers pass `-n` by default, the `pre-commit` hook is either too slow (>1–2 seconds) or producing false positives. Fix or remove the noisy check rather than normalizing bypasses.
- **Bypassing `pre-push` large-file or secret guards**: Skipping a secret scanner or LFS budget check with `git push --no-verify` pushes sensitive data or irreversible blobs to the remote, where history rewrites cannot undo leaked credentials or LFS storage consumption.

## Designing Hooks That Minimally Tempt `--no-verify`

1. **Keep `pre-commit` fast**: Target under 500 ms by running checks only on staged files (`git diff --cached --name-only`) rather than the entire repository.
2. **Move heavy suites out of `pre-commit`**: Run unit tests or type-checking in `pre-push` or CI, not on every local commit.
3. **Provide targeted opt-outs**: If a secret scanner flags a false-positive test fixture, support an inline allowlist comment or per-file ignore rather than forcing the developer to bypass the entire hook with `--no-verify`.
4. **Enforce real policy on the server**: Treat client hooks as fast local feedback; enforce branch protection, required CI checks, and server-side `pre-receive` rules as the authoritative gate.

## Failure Modes

- **Assuming `prepare-commit-msg` is skipped**: Developers often pass `git commit -n` expecting no hooks to run, then get surprised when `prepare-commit-msg` still rewrites the draft commit message.
- **Silent policy gaps**: Teams that rely solely on client-side `pre-commit` without CI enforcement discover that `--no-verify` commits land on `main` unvalidated. Always mirror critical checks in CI.
