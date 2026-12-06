---
title: Theory
---

# Theory: CI is a Function from Git Events to Jobs

A Continuous Integration (CI) system is an event-driven state machine layered on top of a Git repository. At its core, CI implements a mapping from a **Git ref mutation** and **repository configuration** to an **execution graph** whose terminal output is a signed or authenticated status attached to a specific commit OID:

$$\text{CI}(\text{event}, \text{ref}, \text{old\_oid}, \text{new\_oid}) \rightarrow \text{JobGraph}(\text{commit\_oid}) \rightarrow \text{Status}(\text{commit\_oid}, \text{state})$$

Understanding this exact mapping—especially *which commit OID* is checked out and *which branch* supplies the pipeline definition—is the foundation for reliable builds and secure runner isolation.

## The Event-to-Job Execution Pipeline

Every modern CI platform (GitHub Actions, GitLab CI/CD, Forgejo Actions, Buildkite) follows the same five-stage pipeline:

1. **Event emission**: A `post-receive` hook or platform merge/PR action emits an immutable event payload containing `ref`, `before` (`old_oid`), `after` (`new_oid`), actor identity, and event type (`push`, `pull_request`, `merge_group`, `schedule`).
2. **Pipeline resolution**: The CI controller reads the workflow definition (`.github/workflows/*.yml`, `.gitlab-ci.yml`) from a deterministic ref—usually `new_oid`, though certain PR events intentionally read from the **base** branch.
3. **Graph scheduling**: The controller expands matrices, evaluates `if:` / `rules:` conditions, resolves `needs:` dependencies into a DAG of jobs, and enqueues each job onto a runner pool.
4. **Hermetic execution**: An ephemeral runner checks out the target commit OID, restores caches, injects scoped credentials (`GITHUB_TOKEN`, `CI_JOB_TOKEN`, OIDC JWT), and runs steps.
5. **Status publication**: The runner streams logs and posts a terminal state (`success`, `failure`, `cancelled`, `skipped`) keyed by `commit_oid` and `check_name` back to the VCS server, which governance rulesets then evaluate (see [Protecting Branches](../02-governance/02-protecting-branches.md)).

## Which Commit OID Does CI Actually Test?

A common source of subtle CI bugs is assuming CI always checks out the tip of your feature branch:

| Trigger Event | Workflow Definition Read From | Code Checked Out by Default | Primary Use Case |
| :--- | :--- | :--- | :--- |
| `push` (branch/tag) | `after` (`new_oid`) | `after` (`new_oid`) | Branch CI, tag releases, `main` post-merge builds |
| `pull_request` (GitHub) / `merge_request` (GitLab merged-result) | PR head (or base if merged-result) | Synthetic merge commit `refs/pull/<n>/merge` (`base + head`) | Testing how the PR behaves *after* merging into current `main` |
| `merge_group` | Speculative merge commit | Speculative merge commit (`main + batch`) | Merge queue verification before fast-forwarding `main` |
| `pull_request_target` (GitHub) | **Target base branch (`main`)** | **Target base branch (`main`)** | Commenting/labeling fork PRs safely without running untrusted code |

> [!CAUTION]
> On GitHub, `pull_request_target` executes workflow YAML from `main` with **write permissions and access to repository secrets**, even for PRs opened from untrusted public forks. If a `pull_request_target` workflow explicitly checks out `github.event.pull_request.head.sha` and runs `npm test`, `make`, or `./script.sh`, any external attacker can open a PR that exfiltrates all repository secrets. Never check out and execute untrusted PR head code inside `pull_request_target`.

## Determinism, Reproducibility, and Hermeticity

Because CI builds run on clean, ephemeral machines, non-determinism creeps in wherever inputs are unpinned:

- **Unpinned actions and base images**: Referencing `uses: actions/checkout@v4` or `image: node:20` resolves mutable tags at runtime. In 2025–2026 production pipelines, pin third-party actions by **full 40-character commit SHA** (e.g., `actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2`) and container images by `@sha256:...` digest.
- **Clone depth vs. Git metadata**: Shallow clones (`git clone --depth=1`) are fast, but break tools that inspect history—such as `git describe --tags`, `git diff --merge-base`, semantic-release changelogs, or coverage diffing. Fetch only what is needed (`--filter=blob:none` or `fetch-depth: 2` / explicit base-branch fetch).
- **Submodules and LFS**: Default checkouts often skip submodules and Git LFS pointers unless explicitly enabled, causing builds to fail or package 130-byte LFS pointer files instead of binaries.

## Idempotency, Zero OIDs, and Concurrency

Webhooks and internal event buses provide **at-least-once** delivery. A CI dispatcher must handle three edge cases cleanly:

1. **Duplicate deliveries**: Deduplicate on the platform's unique delivery UUID (`X-GitHub-Delivery`) so a network retry does not launch duplicate production deploy jobs.
2. **Branch creation and deletion (`0000...` OID)**: When a branch is deleted, `after` is all zeroes (`0000000000000000000000000000000000000000`). Attempting `git checkout $AFTER` crashes naive CI scripts. Always guard on `after != ZERO_OID`.
3. **Superseded pushes**: When a developer force-pushes three times in two minutes while iterating on a PR, running all three pipelines wastes runner capacity and risks an older run finishing last and posting a stale status. Configure **concurrency groups** (`concurrency: { group: ${{ github.workflow }}-${{ github.ref }}, cancel-in-progress: true }`) on PR branches—while setting `cancel-in-progress: false` on `main` and release tags so production deployments are never aborted mid-flight.

## Runnable Example: Simulating a Git-Event-to-Job Dispatcher

The Python script below models the core CI dispatcher loop: it parses a `post-receive` tuple (`old_oid new_oid refname`), ignores branch deletions, checks out the exact `new_oid` into an isolated temporary worktree, executes a deterministic check, and outputs a structured status payload keyed by `commit_oid`.

```python
#!/usr/bin/env python3
"""Minimal event-to-job CI dispatcher driven by Git post-receive tuples."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ZERO_OID = "0" * 40


def run_ci_for_event(repo_path: Path, old_oid: str, new_oid: str, refname: str) -> dict:
    if new_oid == ZERO_OID:
        return {"ref": refname, "commit_oid": new_oid, "state": "skipped", "reason": "ref deleted"}

    with tempfile.TemporaryDirectory(prefix="ci-runner-") as tmpdir:
        worktree = Path(tmpdir) / "workspace"
        # Materialize exact new_oid without mutating the bare repo
        subprocess.run(
            ["git", "-C", str(repo_path), "worktree", "add", "--detach", str(worktree), new_oid],
            check=True,
            capture_output=True,
        )
        try:
            # Example deterministic check: verify no files exceed 1 MiB
            proc = subprocess.run(
                ["git", "-C", str(worktree), "ls-files", "-z"],
                check=True,
                capture_output=True,
            )
            oversized = []
            for rel in proc.stdout.decode("utf-8").split("\0"):
                if not rel:
                    continue
                size = (worktree / rel).stat().st_size
                if size > 1_048_576:
                    oversized.append(rel)

            state = "failure" if oversized else "success"
            return {
                "ref": refname,
                "old_oid": old_oid,
                "commit_oid": new_oid,
                "check": "ci/max-file-size",
                "state": state,
                "oversized_files": oversized,
            }
        finally:
            subprocess.run(
                ["git", "-C", str(repo_path), "worktree", "remove", "--force", str(worktree)],
                check=False,
                capture_output=True,
            )


if __name__ == "__main__":
    if len(sys.argv) != 5:
        print(f"Usage: {sys.argv[0]} <bare_repo> <old_oid> <new_oid> <refname>", file=sys.stderr)
        raise SystemExit(2)

    repo = Path(sys.argv[1])
    result = run_ci_for_event(repo, sys.argv[2], sys.argv[3], sys.argv[4])
    print(json.dumps(result, indent=2))
```

Test it against any local repository by passing `$(git rev-parse HEAD~1) $(git rev-parse HEAD) refs/heads/main`.

## Common Failure Modes

- **Out-of-order status overwrites**: Without concurrency cancellation or commit-OID validation, a slow run for `commit A` can finish after `commit B` and overwrite the PR's visual check summary if a custom integration posts to the wrong OID.
- **Cancelling production deploys**: Applying `cancel-in-progress: true` globally across `main` causes a second merge to kill an in-flight Terraform `apply` or database migration mid-run, leaving infrastructure in a half-applied locked state.
- **Shallow-clone merge-base failures**: Running `git diff origin/main...HEAD` in a `depth=1` clone fails with `fatal: no merge base` because the common ancestor commit was not fetched.
