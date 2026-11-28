---
title: 'CI/CD Pipelines, OIDC, and Pulumi Deployments'
---

# CI/CD Pipelines, OIDC, and Pulumi Deployments

Running `pulumi up` from a laptop works during prototyping, but team-owned infrastructure needs repeatable automation: pull requests must post exact resource diffs for peer review, merges to `main` must serialize updates against locked state, long-lived static cloud keys must disappear in favor of short-lived OIDC tokens, and scheduled jobs must catch out-of-band console drift. You can implement this either in your existing CI runner (GitHub Actions or GitLab CI) or offload execution entirely to **Pulumi Deployments**.

![CI/CD and Pulumi Deployments pipeline showing Git PR previews, main branch deployments, scheduled drift detection, OIDC token exchange, and locked stack execution.](../../images/diagram-pulumi-cicd-deployments.svg)

## The standard IaC pipeline contract

Regardless of which CI vendor you run, production Pulumi pipelines enforce the same four rules:

| Trigger | Pulumi command | Key flags & guardrails |
| :--- | :--- | :--- |
| **Pull Request opened/updated** | `pulumi preview` | `--non-interactive --diff`, post summary comment on PR, run CrossGuard `--policy-pack` |
| **Merge to `main`** | `pulumi up` | `--non-interactive --yes`, strict **concurrency group** per stack so two merges never race |
| **Scheduled cron (nightly/hourly)** | `pulumi refresh` | `--preview-only --expect-no-changes` (exits non-zero and alerts on drift) |
| **Ephemeral PR close** | `pulumi destroy` | `--non-interactive --yes` followed by `pulumi stack rm --yes` |

> [!IMPORTANT]
> **Always serialize deployments per stack**
>
> Even when your backend locks state during an update, parallel CI runs on the same stack fail with lock contention or race against each other's preview. Configure `concurrency: group: pulumi-<stack>` in GitHub Actions or `resource_group: pulumi-<stack>` in GitLab CI.

## Keyless authentication with OIDC

Storing static `AWS_ACCESS_KEY_ID` or GCP service-account JSON keys in CI repository secrets creates permanent credentials that are tedious to rotate and risky if leaked. Instead, configure **OpenID Connect (OIDC)** trust between your CI provider (or Pulumi Cloud) and your cloud IAM provider:

1. The CI runner requests a signed, short-lived OIDC JWT from GitHub/GitLab/Pulumi Cloud containing claims (`repository`, `ref`, `environment`).
2. The cloud provider verifies the JWT signature and claims against an IAM trust policy (for example, `repo:acme/infra:ref:refs/heads/main`).
3. Cloud STS mints temporary credentials valid only for the duration of the job (typically 15–60 minutes).

You can exchange OIDC tokens either directly inside your CI job (`aws-actions/configure-aws-credentials@v4` or `google-github-actions/auth@v2`) or centrally inside a **Pulumi ESC** environment ([Pulumi ESC](../02-workflows/02-pulumi-esc.md)) bound to your stack.

## GitHub Actions: PR preview + merge deploy + drift schedule

Use `pulumi/actions@v5` with `concurrency` locking, `id-token: write` for OIDC, and separate workflows (or conditional jobs) for PR previews versus `main` deployments:

```yaml
# .github/workflows/infra.yml
name: Infrastructure CI/CD

on:
  pull_request:
    branches: [main]
  push:
    branches: [main]
  schedule:
    - cron: "0 6 * * 1-5"   # Weekday 06:00 UTC drift check

permissions:
  id-token: write           # Required for AWS/GCP/Azure/Pulumi OIDC
  contents: read
  pull-requests: write      # Required to comment preview diffs on PRs

concurrency:
  group: pulumi-prod-infra
  cancel-in-progress: false # Never cancel an in-flight pulumi up!

jobs:
  pulumi:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
          cache: pip

      - name: Install dependencies
        run: |
          python -m venv venv
          ./venv/bin/pip install -r requirements.txt

      - name: Configure short-lived AWS credentials via OIDC
        uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ vars.AWS_DEPLOY_ROLE_ARN }}
          aws-region: us-east-1

      - name: Preview on Pull Request
        if: github.event_name == 'pull_request'
        uses: pulumi/actions@v5
        with:
          command: preview
          stack-name: acme/core-infra/prod
          work-dir: .
          comment-on-pr: true
          diff: true
        env:
          PULUMI_ACCESS_TOKEN: ${{ secrets.PULUMI_ACCESS_TOKEN }}

      - name: Deploy on merge to main
        if: github.event_name == 'push'
        uses: pulumi/actions@v5
        with:
          command: up
          stack-name: acme/core-infra/prod
          work-dir: .
        env:
          PULUMI_ACCESS_TOKEN: ${{ secrets.PULUMI_ACCESS_TOKEN }}

      - name: Scheduled drift check
        if: github.event_name == 'schedule'
        run: |
          pulumi stack select acme/core-infra/prod
          pulumi refresh --preview-only --expect-no-changes --diff
        env:
          PULUMI_ACCESS_TOKEN: ${{ secrets.PULUMI_ACCESS_TOKEN }}
```

> [!WARNING]
> **Set `cancel-in-progress: false` on `up` jobs**
>
> Canceling a running `pulumi up` mid-flight interrupts provider CRUD calls and can leave pending operations in state that require `pulumi cancel` or `pulumi refresh` to recover. Only enable `cancel-in-progress: true` on isolated `preview`-only jobs.

## GitLab CI: merge request previews and `resource_group` serialization

In GitLab CI, use `id_tokens` for OIDC federation and `resource_group` to guarantee sequential execution per stack:

```yaml
# .gitlab-ci.yml
stages:
  - preview
  - deploy
  - drift

default:
  image: pulumi/pulumi-python:3.136.0
  before_script:
    - python3 -m venv venv && ./venv/bin/pip install -r requirements.txt

variables:
  PULUMI_STACK: "acme/core-infra/prod"

pulumi_preview:
  stage: preview
  id_tokens:
    GITLAB_OIDC_TOKEN:
      aud: https://sts.amazonaws.com
  script:
    - pulumi stack select "$PULUMI_STACK"
    - pulumi preview --non-interactive --diff
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"

pulumi_up:
  stage: deploy
  resource_group: pulumi-prod-infra
  id_tokens:
    GITLAB_OIDC_TOKEN:
      aud: https://sts.amazonaws.com
  script:
    - pulumi stack select "$PULUMI_STACK"
    - pulumi up --non-interactive --yes
  rules:
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH && $CI_PIPELINE_SOURCE == "push"

drift_check:
  stage: drift
  script:
    - pulumi stack select "$PULUMI_STACK"
    - pulumi refresh --preview-only --expect-no-changes
  rules:
    - if: $CI_PIPELINE_SOURCE == "schedule"
```

If you run a DIY S3/GCS backend instead of Pulumi Cloud in GitHub Actions or GitLab CI, pass `PULUMI_BACKEND_URL` (e.g. `s3://acme-pulumi-state`) and `PULUMI_CONFIG_PASSPHRASE` (or a KMS secrets provider) as masked CI variables, and run `pulumi login "$PULUMI_BACKEND_URL"` before `pulumi stack select`.

## Pulumi Deployments: managed execution without YAML glue

Maintaining runner images, Python virtual environments, OIDC boilerplate, and PR bots across dozens of repositories adds operational overhead. **Pulumi Deployments** runs `preview`, `up`, `refresh`, and `destroy` inside isolated managed runners orchestrated by Pulumi Cloud:

- **Git Push-to-Deploy & Review Stacks**: Connect a repository once; PRs automatically trigger previews (or spin up ephemeral Review Stacks on PR open and destroy them on PR close), and merges to `main` deploy automatically.
- **Native Drift Detection & Remediation**: Schedule hourly or daily drift scans directly on a stack. Choose **alert-only** (Slack/webhook notification) or **auto-remediate** (revert unauthorized console changes back to Git state automatically).
- **OIDC + ESC Integration**: Bind a Pulumi ESC environment ([Pulumi ESC](../02-workflows/02-pulumi-esc.md)) to the stack so Deployments mints fresh cloud credentials per execution without storing static secrets in any CI system.
- **Deployments REST API & Automation API Remote**: Trigger remote deployments programmatically via `auto.create_or_select_remote_stack(...)` when building internal developer portals.

| Capability | Self-managed CI (GitHub / GitLab) | Pulumi Deployments |
| :--- | :--- | :--- |
| **Backend support** | Pulumi Cloud or DIY (`s3://`, `gs://`, `azblob://`) | Pulumi Cloud (or self-hosted Agent Pools) |
| **Runner & virtualenv setup** | Maintained by your team in YAML | Managed (customizable via executor image / pre-run hooks) |
| **PR diff comments & Review Stacks** | Configured via actions / scripts | Built-in |
| **Scheduled drift + auto-remediation** | Custom cron job + alerting script | Built-in schedule, notifications, and remediation policy |
| **Private VPC / on-prem access** | Self-hosted CI runners | Customer-hosted Deployment Agent Pools |

## Hands-on lab: simulate the non-interactive CI contract locally

In this lab you will reproduce the exact non-interactive CI workflow locally (`PULUMI_CONFIG_PASSPHRASE`, `--non-interactive`, `--diff`, JSON preview parsing, and `--expect-no-changes` drift detection) using a local filesystem backend and `pulumi_random`.

### Step 1: Initialize a local stack with an explicit passphrase

```bash
export PULUMI_BACKEND_URL="file://$HOME/pulumi-labs/11-cicd-state"
export PULUMI_CONFIG_PASSPHRASE="ci-lab-passphrase-change-me"
mkdir -p "$HOME/pulumi-labs/11-cicd-state" ~/pulumi-labs/11-cicd && cd ~/pulumi-labs/11-cicd
pulumi login "$PULUMI_BACKEND_URL"
pulumi new python --name cicd-lab --description "Local CI simulation" --stack prod --yes
./venv/bin/pip install pulumi-random
```

Replace `__main__.py`:

```python
import pulumi
import pulumi_random as random

release_id = random.RandomString(
    "release-id",
    length=8,
    special=False,
    upper=False,
)

pulumi.export("release_id", release_id.result)
```

### Step 2: Run the PR preview contract and extract a JSON diff summary

CI pipelines parse `pulumi preview --json` to enforce change limits (such as blocking PRs that plan unexpected deletions) or post compact PR summaries:

```bash
pulumi preview --non-interactive --diff --json > preview.json
python3 - << 'EOF'
import json

with open("preview.json") as f:
    report = json.load(f)

summary = report.get("changeSummary", {})
print("Planned steps:", summary)
if summary.get("delete", 0) > 0 or summary.get("replace", 0) > 0:
    raise SystemExit("Blocked: destructive changes require manual approval!")
EOF
```

### Step 3: Run the merge `up` and scheduled drift check contracts

```bash
# Merge-to-main step
pulumi up --non-interactive --yes

# Scheduled drift check step (exits 0 when state == live)
pulumi refresh --non-interactive --preview-only --expect-no-changes
echo "Drift check exit code: $?"
```

### Step 4: Clean up

```bash
pulumi destroy --non-interactive --yes
pulumi stack rm prod --yes
unset PULUMI_BACKEND_URL PULUMI_CONFIG_PASSPHRASE
```

## Common pitfalls

| Mistake | Consequence | Fix |
| :--- | :--- | :--- |
| Running `pulumi up` without `--non-interactive` in CI | Pipeline hangs waiting for stdin prompt if auth or passphrase is missing | Always pass `--non-interactive` so missing inputs fail fast |
| Enabling `cancel-in-progress: true` on deploy jobs | Aborts an active `up`, leaving locked or pending operations in state | Only cancel stale `preview` jobs; queue `up` jobs sequentially |
| Using static IAM keys in repo secrets | Long-lived credential sprawl and painful key rotation | Federate GitHub/GitLab/Pulumi OIDC roles with short-lived STS tokens |
| Granting PRs from forks access to production `up` tokens | Untrusted PR code can exfiltrate secrets or mutate prod | Run `preview` on PRs with read-only / scoped credentials; run `up` only after merge |

## Summary

- Standardize IaC pipelines around four stages: **PR `preview`**, **merge `up` (serialized per stack)**, **scheduled `refresh --expect-no-changes`**, and **ephemeral `destroy`**.
- Replace static cloud credentials with **OIDC workload identity** scoped to repository, branch, and stack environment.
- Choose **GitHub Actions / GitLab CI** when you need custom runner control or DIY backends; choose **Pulumi Deployments** for zero-maintenance PR previews, Review Stacks, and built-in drift remediation.

## Sources

- [Continuous Delivery with Pulumi](https://www.pulumi.com/docs/iac/packages-and-automation/continuous-delivery/)
- [Pulumi GitHub Actions](https://www.pulumi.com/docs/iac/packages-and-automation/continuous-delivery/github-actions/)
- [Pulumi GitLab CI](https://www.pulumi.com/docs/iac/packages-and-automation/continuous-delivery/gitlab-ci/)
- [Pulumi Deployments](https://www.pulumi.com/docs/deployments/deployments/)
- [Configuring OpenID Connect (OIDC)](https://www.pulumi.com/docs/deployments/deployments/oidc/)
