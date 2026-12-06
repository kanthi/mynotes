---
title: Governance Automation
---

# Governance Automation

Configuring branch protection, team permissions, and repository security settings by clicking checkboxes in a web UI fails as soon as an organization crosses a few dozen repositories. Admins forget settings on newly created repos, hotfix overrides never get reverted, and auditors have no single source of truth. Production VCS operators manage governance declaratively as **Infrastructure as Code (IaC)** and **Policy as Code**.

## Declarative Repository Management (OpenTofu / Terraform)

Instead of imperative bash scripts calling REST APIs, use a declarative state-driven tool such as OpenTofu or Terraform (`integrations/github`, `gitlabhq/gitlab`, or community Forgejo/Gitea providers) stored in a dedicated `vcs-governance` repository:

- **Single source of truth**: Every repository, team, `CODEOWNERS` baseline, and ruleset lives in version-controlled `.tf` files reviewed via Pull Request.
- **Organization-level inheritance**: Where the platform supports it (GitHub Organization Rulesets, GitLab Group-level MR settings), apply baseline rules once at the org/group tier using repository-name or custom-property selectors (`tier = "production"`), rather than duplicating 500 per-repo resources.
- **Drift detection**: A scheduled CI job runs `tofu plan -detailed-exitcode` every night. Exit code `2` pages or opens an issue whenever an admin manually modifies a setting in the web UI.

> [!IMPORTANT]
> Authenticate your governance automation with a **scoped GitHub App / service account** (not a human admin's personal access token), and store its private key or OIDC federation config outside the repository it governs. Always include the automation App in the ruleset's bypass list only if it needs to push bootstrap files—otherwise, keep the governance repo itself protected by peer review.

## Safe Rollout: Evaluate Before Enforcing

Flipping an org-wide rule directly to `active` across 300 repositories on a Monday morning will halt deployments if teams have slight variations in status-check names or signing setups.

Use a three-phase rollout:

1. **Audit (`evaluate` mode)**: Deploy the ruleset with `enforcement = "evaluate"` (or run an API audit script in read-only mode) for 1–2 weeks. Collect telemetry on which repos and workflows would have been blocked.
2. **Remediate**: Open automated PRs (via `multi-gitter` or Renovate) to fix missing `CODEOWNERS`, standardize required CI job names, or enable commit signing.
3. **Enforce (`active` mode)**: Switch `enforcement = "active"` in a single reviewed commit, keeping a documented break-glass bypass team for incidents.

## Policy as Code with OPA / Conftest

OpenTofu manages *desired state*, while Open Policy Agent (OPA / `conftest`) enforces **invariants** on the plan or exported ruleset JSON before `apply` runs:

- No repository may be `visibility = "public"` unless `secret_scanning` and `push_protection` are enabled.
- Every `production`-tagged repository must require `required_approving_review_count >= 2` and `dismiss_stale_reviews_on_push = true`.
- Bypass lists may never contain `RepositoryRole: write` or `RepositoryRole: maintain`.

## Runnable Example: OpenTofu Ruleset + OPA Policy Validation

The following OpenTofu configuration defines a repository and a GitHub Ruleset for its default branch, using an org-level custom property or explicit repo target:

```hcl
# main.tf
terraform {
  required_version = ">= 1.6.0"
  required_providers {
    github = {
      source  = "integrations/github"
      version = "~> 6.0"
    }
  }
}

resource "github_repository" "payments_api" {
  name                   = "payments-api"
  visibility             = "private"
  delete_branch_on_merge = true
  vulnerability_alerts   = true

  security_and_analysis {
    secret_scanning {
      status = "enabled"
    }
    secret_scanning_push_protection {
      status = "enabled"
    }
  }
}

resource "github_repository_ruleset" "payments_main" {
  name        = "protect-default-branch"
  repository  = github_repository.payments_api.name
  target      = "branch"
  enforcement = "active"

  conditions {
    ref_name {
      include = ["~DEFAULT_BRANCH"]
      exclude = []
    }
  }

  rules {
    deletion                = true
    non_fast_forward        = true
    required_linear_history = true

    pull_request {
      required_approving_review_count   = 2
      dismiss_stale_reviews_on_push     = true
      require_code_owner_review         = true
      require_last_push_approval        = true
      required_review_thread_resolution = true
    }

    required_status_checks {
      strict_required_status_checks_policy = true
      required_check {
        context        = "ci / test-and-lint"
        integration_id = 15368 # GitHub Actions
      }
    }
  }
}
```

Pair this with an OPA Rego policy (`policy/ruleset.rego`) evaluated in CI via `tofu show -json tfplan > plan.json && conftest test plan.json`:

```rego
package main

import rego.v1

deny contains msg if {
    some rc in input.resource_changes
    rc.type == "github_repository_ruleset"
    rc.change.after.enforcement == "active"
    some rule in rc.change.after.rules
    some pr in rule.pull_request
    pr.required_approving_review_count < 1
    msg := sprintf("Ruleset %s must require at least 1 approving review", [rc.address])
}

deny contains msg if {
    some rc in input.resource_changes
    rc.type == "github_repository_ruleset"
    rc.change.after.enforcement == "active"
    some rule in rc.change.after.rules
    some pr in rule.pull_request
    not pr.dismiss_stale_reviews_on_push
    msg := sprintf("Ruleset %s must dismiss stale reviews on push", [rc.address])
}
```

## Automated `CODEOWNERS` and IdP Sync

Hardcoding usernames in `CODEOWNERS` rots whenever engineers change teams or leave the company. Standardize on **team handles** (`@org/platform-security`) whose membership is synchronized automatically from your Identity Provider (Okta, Entra ID, Keycloak) via SCIM or directory sync, and run a CI check on every PR that modifies `CODEOWNERS` to verify all referenced teams exist and paths match at least one tracked file.

## Common Failure Modes

- **API rate-limit exhaustion during `plan`/`apply`**: Managing 1,000+ individual `github_repository_ruleset` resources in a single Terraform state hits GitHub's secondary rate limits on every `plan`. Consolidate into **Organization Rulesets** targeted by repository properties, or shard state files by business unit.
- **Self-lockout circular dependency**: Locking down the `vcs-governance` repo itself with a rule that requires a status check from a runner whose credentials are managed by `vcs-governance` deadlocks recovery if the runner breaks. Keep an out-of-band break-glass procedure documented and tested.
- **Unimported brownfield repositories**: Running `tofu apply` on existing repositories without `import` blocks fails with `422 Repository already exists` or overwrites manual branch protections silently. Always import existing resources into state before enabling automated enforcement.
