---
title: CI/CD Integration, GitOps, and Automation Workflows
---

# CI/CD Integration, GitOps, and Automation Workflows

Running `tofu apply` from an engineer's workstation breaks down as soon as more than one person or environment shares an infrastructure repository. Local runs lack an immutable audit trail, rely on long-lived static credentials, drift from the committed branch, and risk concurrent state corruption if locking is misconfigured or bypassed. Production OpenTofu delivery moves every state-mutating operation into an automated pipeline where Git commits are the single source of truth, short-lived OIDC tokens replace static cloud keys, and deterministic saved plans gate every apply.

![Production OpenTofu CI/CD pipeline showing pull request fmt, validate, test, plan, OPA/Trivy gates, human approval, and protected main-branch apply using OIDC short-lived roles.](../../images/diagram-opentofu-gitops-pipeline.svg)

## Core Pipeline Architecture: PR-Time vs. Merge-Time

A production OpenTofu pipeline splits into two distinct phases with different blast radii and identity permissions:

1. **Pull Request (Speculative) Phase**: Runs on every PR commit. Executes `tofu fmt -check -recursive`, `tofu validate`, `tofu test`, static security analysis (Trivy), policy checks on the JSON plan (OPA/Conftest), and a read-only `tofu plan -out=tfplan`. The runner authenticates with a **read-only** cloud role (or a plan-scoped role that can read state and describe cloud resources, but cannot mutate infrastructure).
2. **Main-Branch (Apply) Phase**: Runs only after PR approval, passing status checks, and merge to `main` (or a protected environment branch). Requires an environment protection gate with manual or policy-based approval for production. Authenticates with a **write-capable** cloud role scoped to that environment, re-runs or restores the approved plan, and executes `tofu apply`.

> [!IMPORTANT]
> Never reuse a plan generated on an unmerged PR branch without either re-planning after merge or locking the PR branch against concurrent merges. If two PRs plan against `main` simultaneously and PR #1 merges first, PR #2's saved plan is stale and can silently revert PR #1's changes unless `tofu apply` detects the state serial mismatch or re-plans on `main`.

### Plan-on-PR vs. Re-Plan-on-Merge

| Pattern | How It Works | Strengths | Failure Mode |
| :--- | :--- | :--- | :--- |
| **Saved Plan Artifact** | PR saves `tfplan` (encrypted); merge applies that exact artifact | Guarantees exact reviewed diff is applied | Breaks if another PR merges in between (stale state serial) |
| **Merge Queue + Saved Plan** | GitHub Merge Queue serializes PRs, generates final plan on merge group, then applies | Exact plan guarantee + zero race conditions | Adds queue latency on high-velocity monorepos |
| **Re-Plan on Merge** | PR runs speculative plan; merge runs fresh `tofu plan -out=tfplan && tofu apply tfplan` | Always reflects latest `main` state | Small window between PR review and apply where drift could alter the plan |

In 2025–2026 production setups, **Merge Queue + Saved Plan** (or an orchestrator like Digger/Atlantis that acquires per-directory PR locks) is the gold standard for preventing concurrent apply races.

## Keyless Authentication with OIDC

Static `AWS_ACCESS_KEY_ID` or GCP service account JSON keys stored in CI secrets are a primary lateral-movement target. Modern pipelines use OpenID Connect (OIDC) federation so the CI runner exchanges a signed, short-lived JWT (valid for 5–15 minutes) for temporary cloud credentials scoped to the exact repository, branch, and environment.

### AWS IAM Role Trust Policy for GitHub Actions

Scope the `sub` claim tightly. Using a wildcard on `repo:org/*` allows any repository in the organization—including forked or sandbox repos—to assume production roles.

```hcl
resource "aws_iam_openid_connect_provider" "github" {
  url             = "https://token.actions.githubusercontent.com"
  client_id_list  = ["sts.amazonaws.com"]
  thumbprint_list = ["6938fd4d98bab03faadb97b34396831e3780aea1"]
}

data "aws_iam_policy_document" "gha_prod_assume" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    # Restrict write-capable role strictly to the GitHub "production" environment
    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:acme-platform/infra-live:environment:production"]
    }
  }
}

resource "aws_iam_role" "tofu_prod_apply" {
  name               = "tofu-prod-apply"
  assume_role_policy = data.aws_iam_policy_document.gha_prod_assume.json
  max_session_duration = 3600
}
```

For PR plans, create a separate role (`tofu-prod-plan`) whose `sub` condition allows `repo:acme-platform/infra-live:pull_request` and whose IAM permissions grant `ReadOnlyAccess` plus `s3:GetObject` / `s3:PutObject` (or DynamoDB/S3 lockfile permissions) on the state backend only.

> [!CAUTION]
> Remember that OpenTofu's `tofu plan` acquires a state lock by default (`-lock=true`) and may write lock metadata to the backend. A purely read-only S3 policy will cause `tofu plan` to fail acquiring the lock unless you either grant lock-key write permissions (`s3:PutObject`, `s3:DeleteObject` scoped to `*.tflock` with S3 native locking) or pass `-lock=false` on speculative PR plans.

## Production GitHub Actions Workflow

The following workflow implements a complete OpenTofu 1.11+ pipeline using the official `opentofu/setup-opentofu` action, OIDC authentication, state encryption passphrase injection from GitHub Environments, Trivy misconfiguration scanning, OPA/Conftest policy evaluation, and a protected production apply job.

```yaml
name: OpenTofu Delivery Pipeline

on:
  pull_request:
    paths:
      - "envs/prod/**"
      - "modules/**"
      - "policies/**"
  push:
    branches:
      - main
    paths:
      - "envs/prod/**"
      - "modules/**"

permissions:
  id-token: write
  contents: read
  pull-requests: write

concurrency:
  group: tofu-prod-${{ github.ref }}
  cancel-in-progress: false

env:
  TF_IN_AUTOMATION: "true"
  TF_INPUT: "false"
  TOFU_VERSION: "1.11.2"
  WORKING_DIR: "envs/prod"

jobs:
  validate-and-plan:
    name: Validate, Test & Speculative Plan
    if: github.event_name == 'pull_request'
    runs-on: ubuntu-latest
    environment: prod-plan
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Setup OpenTofu
        uses: opentofu/setup-opentofu@v1
        with:
          tofu_version: ${{ env.TOFU_VERSION }}

      - name: Configure AWS Credentials (Read-Only Plan Role)
        uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ vars.AWS_PLAN_ROLE_ARN }}
          aws-region: us-east-1

      - name: Format & Validate
        working-directory: ${{ env.WORKING_DIR }}
        run: |
          tofu fmt -check -recursive
          tofu init -backend=true
          tofu validate

      - name: Run OpenTofu Native Tests
        working-directory: ${{ env.WORKING_DIR }}
        run: tofu test

      - name: Generate Binary & JSON Plans
        working-directory: ${{ env.WORKING_DIR }}
        env:
          TF_VAR_state_encryption_passphrase: ${{ secrets.STATE_ENCRYPTION_PASSPHRASE }}
        run: |
          tofu plan -lock=false -out=tfplan.binary
          tofu show -json tfplan.binary > tfplan.json

      - name: Trivy IaC Misconfiguration Scan
        uses: aquasecurity/trivy-action@0.28.0
        with:
          scan-type: "config"
          scan-ref: "${{ env.WORKING_DIR }}"
          severity: "CRITICAL,HIGH"
          exit-code: "1"

      - name: OPA / Conftest Plan Evaluation
        run: |
          conftest test ${{ env.WORKING_DIR }}/tfplan.json --policy policies/opa

      - name: Post Plan Summary to PR
        uses: actions/github-script@v7
        with:
          script: |
            const fs = require('fs');
            const plan = JSON.parse(fs.readFileSync('${{ env.WORKING_DIR }}/tfplan.json', 'utf8'));
            const changes = (plan.resource_changes || []).filter(
              r => !r.change.actions.includes('no-op') && !r.change.actions.includes('read')
            );
            const summary = changes.map(c => `- \`${c.address}\`: ${c.change.actions.join(', ')}`).join('\n');
            await github.rest.issues.createComment({
              issue_number: context.issue.number,
              owner: context.repo.owner,
              repo: context.repo.repo,
              body: `### OpenTofu Plan (${changes.length} changes)\n\n${summary || 'No infrastructure changes.'}`
            });

  apply:
    name: Apply to Production
    if: github.ref == 'refs/heads/main' && github.event_name == 'push'
    runs-on: ubuntu-latest
    environment: production
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Setup OpenTofu
        uses: opentofu/setup-opentofu@v1
        with:
          tofu_version: ${{ env.TOFU_VERSION }}

      - name: Configure AWS Credentials (Apply Role)
        uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ vars.AWS_APPLY_ROLE_ARN }}
          aws-region: us-east-1

      - name: Init, Plan, Policy Check & Apply
        working-directory: ${{ env.WORKING_DIR }}
        env:
          TF_VAR_state_encryption_passphrase: ${{ secrets.STATE_ENCRYPTION_PASSPHRASE }}
        run: |
          tofu init
          tofu plan -out=tfplan.binary
          tofu show -json tfplan.binary > tfplan.json
          conftest test tfplan.json --policy ../../policies/opa
          tofu apply -auto-approve tfplan.binary
```

Notice three critical details in this workflow:

- `concurrency.cancel-in-progress: false` ensures an in-flight `tofu apply` is never killed mid-flight by a subsequent push to `main`, which would leave cloud resources created but missing from remote state.
- `TF_IN_AUTOMATION=true` suppresses interactive tips and adjusts OpenTofu CLI output for log readability.
- `TF_INPUT=false` forces immediate failure rather than hanging for 6 hours if a variable lacks a default or environment value.

> [!WARNING]
> Never upload `tfplan.binary` or `tfplan.json` as unencrypted GitHub Actions artifacts in public or broadly readable repositories. Plan files contain every resolved attribute of every resource—including secrets from data sources or sensitive variables—in plaintext (unless OpenTofu state/plan encryption is explicitly configured with a `plan` block in `terraform { encryption { ... } }`).

## GitLab CI with Managed State and Merge Request Gates

GitLab CI provides built-in HTTP state storage and lock management, plus native `terraform` report artifacts that render plan diffs directly in the Merge Request widget.

```yaml
stages:
  - validate
  - plan
  - apply

image:
  name: ghcr.io/opentofu/opentofu:1.11.2
  entrypoint: [""]

variables:
  TF_ROOT: "${CI_PROJECT_DIR}/envs/prod"
  TF_STATE_NAME: "prod"
  TF_IN_AUTOMATION: "true"
  TF_INPUT: "false"

before_script:
  - cd "${TF_ROOT}"
  - |
    tofu init \
      -backend-config="address=${CI_API_V4_URL}/projects/${CI_PROJECT_ID}/terraform/state/${TF_STATE_NAME}" \
      -backend-config="lock_address=${CI_API_V4_URL}/projects/${CI_PROJECT_ID}/terraform/state/${TF_STATE_NAME}/lock" \
      -backend-config="unlock_address=${CI_API_V4_URL}/projects/${CI_PROJECT_ID}/terraform/state/${TF_STATE_NAME}/lock" \
      -backend-config="username=gitlab-ci-token" \
      -backend-config="password=${CI_JOB_TOKEN}" \
      -backend-config="lock_method=POST" \
      -backend-config="unlock_method=DELETE"

validate:
  stage: validate
  script:
    - tofu fmt -check -recursive
    - tofu validate
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH

plan:
  stage: plan
  script:
    - tofu plan -out=plan.cache
    - tofu show -json plan.cache > plan.json
  artifacts:
    paths:
      - ${TF_ROOT}/plan.cache
    reports:
      terraform: ${TF_ROOT}/plan.json
    expire_in: 1 day
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH

apply:
  stage: apply
  script:
    - tofu apply -auto-approve plan.cache
  dependencies:
    - plan
  environment:
    name: production
  resource_group: production-tofu
  when: manual
  rules:
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
```

Setting `resource_group: production-tofu` in GitLab CI serializes all apply jobs across pipelines targeting production, complementing the backend HTTP lock.

## GitOps Orchestrators: Atlantis, Digger, and OpenTofu-Native Runners

Raw CI workflows become difficult to manage once a monorepo grows to dozens of root modules (networking, IAM, EKS, RDS, observability). GitOps orchestrators solve path-based change detection, PR-level directory locking, and comment-driven workflows (`plan` / `apply`).

### Orchestrator Comparison (2025–2026)

| Tool | Execution Model | State & Secret Boundary | Best Fit |
| :--- | :--- | :--- | :--- |
| **Digger** | Runs inside your existing GitHub Actions / GitLab CI runners | Credentials and state never leave your CI runner | Teams wanting Atlantis-style PR locks without hosting a long-lived server |
| **Atlantis** | Self-hosted stateful server with webhook listener and local workspace disk | Server holds cloud credentials and executes `tofu` directly | Organizations with strict private-network runner requirements and dedicated platform ops |
| **Terramate** | Orchestration CLI + optional Cloud control plane; generates change-detected DAGs | Executes in your CI runner; supports `terramate run --changed` | Large monorepos needing dependency-ordered stack execution and code generation |
| **Scalr / Spacelift / Env0** | Managed or self-hosted agent control planes with OPA, drift, and RBAC | Agents run in your VPC or SaaS; centralized audit and policy | Enterprises requiring multi-team RBAC, drift schedules, and cost estimation |

### Digger Configuration for OpenTofu

Digger uses a `digger.yml` at the repository root to map directories to workflows and enforce OpenTofu as the binary (`opentofu: true`).

```yaml
projects:
  - name: prod-network
    dir: envs/prod/network
    opentofu: true
    workflow: prod_workflow
  - name: prod-eks
    dir: envs/prod/eks
    opentofu: true
    workflow: prod_workflow
    depends_on:
      - prod-network

workflows:
  prod_workflow:
    plan:
      steps:
        - init
        - plan
        - run: conftest test $PLANFILE --policy ../../policies/opa
    apply:
      steps:
        - apply
```

When a PR modifies `modules/vpc/`, Digger traverses module dependencies, identifies `prod-network` and `prod-eks` as impacted, acquires PR-level locks on both directories so no competing PR can plan against them, and comments the plans back to the PR.

## Provider Caching and Deterministic Builds

CI runners start with an empty filesystem. Downloading 200 MB+ of providers on every job wastes minutes and exposes builds to transient registry outages.

1. **Always commit `.terraform.lock.hcl`**: Run `tofu providers lock -platform=linux_amd64 -platform=linux_arm64 -platform=darwin_arm64` so the lockfile contains cryptographic hashes for both developer macOS laptops and Linux CI runners.
2. **Enable `TF_PLUGIN_CACHE_DIR` with caution**: Caching providers across jobs speeds up `tofu init`, though concurrent `tofu init` processes writing to the same cache directory on a shared runner can race. In GitHub Actions, key the cache on `hashFiles('**/.terraform.lock.hcl')`:

```yaml
- name: Cache OpenTofu Providers
  uses: actions/cache@v4
  with:
    path: ~/.terraform.d/plugin-cache
    key: tofu-plugins-${{ runner.os }}-${{ hashFiles('**/.terraform.lock.hcl') }}
```

3. **Run `tofu init -lockfile=readonly` in CI**: Fails fast if a developer edited `required_providers` without updating `.terraform.lock.hcl`.

## Failure Modes and Recovery Playbooks

### 1. State Lock Left Behind by Cancelled or Timed-Out CI Job

If a runner hits the job timeout or is force-cancelled during `tofu apply`, the lock remains in the backend (`s3` `.tflock` file or DynamoDB row), blocking all subsequent pipelines.

- **Diagnosis**: Read the lock metadata (`ID`, `Who`, `Created`, `Operation`) printed in the CI error log. Verify in the CI UI that the referenced run ID is genuinely terminated.
- **Recovery**: Run `tofu force-unlock -force <LOCK_ID>` from a break-glass pipeline or authorized operator session, then immediately run `tofu plan` to inspect whether any resources were partially created before the crash.

### 2. Stale Plan Error (`Saved plan is stale`)

Occurs when two PRs are planned concurrently and the first merges and mutates state before the second applies its saved `tfplan.binary`.

- **Prevention**: Enable GitHub Merge Queues or an orchestrator with PR directory locks (Digger/Atlantis).
- **Recovery**: Re-trigger the plan job against the updated `main` branch (`git commit --allow-empty` or re-run workflow), review the new diff, and apply.

### 3. Partial Apply Failure Mid-Pipeline

`tofu apply` creates an RDS instance, then fails creating a Route53 record due to a permissions error. OpenTofu records the RDS instance in state (because it succeeded), exits non-zero, and leaves the Route53 record uncreated.

- **Recovery**: Do **not** manually delete the RDS instance in the cloud console. Fix the IAM permission or HCL bug in a new PR, merge, and run `tofu apply` again. OpenTofu's declarative state reconciliation will skip the already-created RDS instance and converge the missing Route53 record.

### 4. Secret Leakage via PR Plan Comments

A PR reads an unmasked secret or passes a sensitive variable into a non-sensitive resource attribute (such as an unencrypted environment variable on a Lambda function), and a naive PR-comment script posts the raw `tofu plan` stdout.

- **Prevention**: Use `ephemeral` resources and `write_only` attributes (introduced in OpenTofu 1.10/1.11; see [Ephemeral Values and Write-Only Attributes](../05-confidence/12a-ephemeral-values-and-write-only-attributes.md)), mark sensitive variables with `sensitive = true`, and parse `tfplan.json` to post only resource addresses and action summaries (`create`, `update`, `delete`) rather than raw attribute diffs in PR comments.
