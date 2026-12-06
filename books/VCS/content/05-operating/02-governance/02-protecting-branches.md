---
title: Protecting Branches
---

# Protecting Branches

Legacy branch protection configured one rule per branch name (`main`, `master`) with flat checkboxes. Modern VCS platforms in 2025–2026 use **composable, pattern-matched rulesets** (GitHub Repository and Organization Rulesets, GitLab Protected Branches with Approval Rules, Forgejo Branch Protection) that evaluate the union of all matching policies across branches and tags.

## Anatomy of a Production Ruleset

A production ruleset separates **what refs are targeted**, **who is exempt**, and **which predicates are enforced**:

1. **Target patterns**: Ref patterns using `fnmatch` or glob syntax (`refs/heads/main`, `refs/heads/release/*`, `refs/tags/v*`). Including `~DEFAULT_BRANCH` ensures protection follows if a repo renames `master` to `main`.
2. **Enforcement state**:
   - `active`: Predicates block non-compliant pushes and merges.
   - `evaluate` (GitHub Rulesets): Predicates are evaluated and logged to the Insights dashboard without blocking developers—essential for dry-running new org-wide policies.
   - `disabled`: Stored but inactive.
3. **Bypass list**: Specific roles, teams, or GitHub Apps/service accounts permitted to bypass rules (ideally restricted to an automated release bot or audited break-glass team).

> [!WARNING]
> Always protect **tag refs** (`refs/tags/v*`) alongside branch refs. If `main` is locked down but `refs/tags/v1.4.2` is mutable, a compromised CI token or developer can force-push a tag to point at a backdoored commit outside `main`, poisoning release pipelines and package registries.

## Essential Protection Controls

### Ref Integrity: Block Deletions and Force-Pushes

- **Restrict deletions**: Rejects `new_oid == 0000...` on matching refs. Prevents accidental `git push origin :main` or scripted cleanup jobs from deleting `main` or release tags.
- **Block force-pushes**: Enforces `git merge-base --is-ancestor old_oid new_oid`. Guarantees commit history on protected refs is append-only.

### Pull Request and Review Gates

- **Require a pull/merge request before merging**: Blocks direct `git push` to `main` for human users; all changes must transit a PR/MR.
- **Required approvals ($N \ge 1$)**: Enforces peer review. High-sensitivity repos (infra, auth, billing) typically require $N \ge 2$.
- **Dismiss stale pull request approvals when new commits are pushed**: Prevents post-approval tampering.
- **Require review from Code Owners**: Reads `.github/CODEOWNERS`, `.gitlab/CODEOWNERS`, or `CODEOWNERS` at the target branch tip and requires approval from at least one owner for every modified path.
- **Require conversation resolution**: Blocks merge while review threads remain unresolved.

### Status Checks and Source Pinning

- **Require status checks to pass before merging**: Lists exact check-run names (for example `ci / unit-tests`, `security / trivy-scan`) that must report `success` (or `skipped` where path-filtered) on the head commit.
- **Pin the status-check source**: On GitHub, always bind each required check to its specific **GitHub App** (such as `GitHub Actions` or your Jenkins/Buildkite App). Leaving the source set to "Any source" allows any user with write access to post a synthetic `success` commit status via the REST API using a personal access token, bypassing CI entirely.

### Merge Queues and Signed Commits

- **Require merge queue**: Routes approved PRs into a serialized speculative test pipeline (`merge_group` events) before advancing `main`.
- **Require signed commits**: Rejects commits lacking a valid GPG, SSH, or X.509 signature verified against the committer's registered public key. (See [Signed Commits on the Server](../05-security/01-signed-commits-on-server.md) for key-trust mechanics.)

## Platform Comparison (2025–2026)

| Capability | GitHub Rulesets | GitLab Protected Branches | Forgejo / Gitea |
| :--- | :--- | :--- | :--- |
| **Org-wide inheritance** | Yes (Organization Rulesets) | Group-level MR approval & push rules | Per-repo (manage via API/Terraform) |
| **Dry-run / audit mode** | `evaluate` enforcement state | Audit events only (no native dry-run) | No native dry-run |
| **Tag protection** | Tag Rulesets (`refs/tags/*`) | Protected Tags | Protected Tags (`v*`) |
| **Status check source pinning** | Yes (`integration_id` per check) | Pipeline jobs (`gitlab-ci`) | Status check context strings |
| **Merge queue** | Native Merge Queue | Native Merge Trains | External (e.g., Mergify / Bors) |

## Runnable Example: Inspecting and Creating a Ruleset via CLI

You can inspect or deploy a GitHub Repository Ruleset declaratively using `gh api`. The payload below enforces fast-forward-only, no deletion, 1 PR approval with stale-review dismissal, `CODEOWNERS`, and a pinned GitHub Actions status check (`integration_id: 15368` is GitHub Actions on github.com) in `evaluate` mode first so you can verify impact safely.

```bash
# Save as ruleset-main.json
cat <<'EOF' > /tmp/ruleset-main.json
{
  "name": "protect-main",
  "target": "branch",
  "enforcement": "evaluate",
  "conditions": {
    "ref_name": {
      "include": ["~DEFAULT_BRANCH"],
      "exclude": []
    }
  },
  "rules": [
    { "type": "deletion" },
    { "type": "non_fast_forward" },
    { "type": "required_linear_history" },
    {
      "type": "pull_request",
      "parameters": {
        "required_approving_review_count": 1,
        "dismiss_stale_reviews_on_push": true,
        "require_code_owner_review": true,
        "require_last_push_approval": true,
        "required_review_thread_resolution": true
      }
    },
    {
      "type": "required_status_checks",
      "parameters": {
        "strict_required_status_checks_policy": true,
        "required_status_checks": [
          {
            "context": "build-and-test",
            "integration_id": 15368
          }
        ]
      }
    }
  ]
}
EOF

# Apply to a repository (requires repo admin)
gh api \
  --method POST \
  -H "Accept: application/vnd.github+json" \
  /repos/OWNER/REPO/rulesets \
  --input /tmp/ruleset-main.json

# List active rulesets and verify effective rules on main
gh api /repos/OWNER/REPO/rules/branches/main
```

For GitLab, branch protection is configured per pattern via the REST API:

```bash
curl --request POST \
  --header "PRIVATE-TOKEN: $GITLAB_TOKEN" \
  --header "Content-Type: application/json" \
  --data '{
    "name": "main",
    "push_access_level": 0,
    "merge_access_level": 30,
    "allow_force_push": false,
    "code_owner_approval_required": true
  }' \
  "https://gitlab.example.com/api/v4/projects/PROJECT_ID/protected_branches"
```

Here `push_access_level: 0` ("No one") blocks all direct pushes, while `merge_access_level: 30` allows Developers and above to merge approved MRs.

## Common Failure Modes

- **Hanging PRs on path-filtered CI**: If a required status check (`build-and-test`) is configured with `paths: ['src/**']` in the workflow YAML, a docs-only PR never triggers the job—and the PR remains permanently blocked waiting for `build-and-test`. Always use a lightweight gatekeeper job (or `dorny/paths-filter` inside an always-run job) that reports `success` when skipped.
- **Silent `CODEOWNERS` syntax errors**: A typo in `.github/CODEOWNERS` (such as referencing a team without `@org/` prefix or an unescaped space) can invalidate a rule line, silently dropping required reviewers. Validate `CODEOWNERS` via the platform API (`GET /repos/{owner}/{repo}/codeowners/errors`) in CI.
- **Unprotected legacy `master` or release branches**: When migrating from `master` to `main`, or creating `release/2026.04`, pattern rules (`refs/heads/release/*`) prevent newly cut release branches from remaining wide open.
