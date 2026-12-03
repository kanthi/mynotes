---
title: 'CI/CD Pipelines, OIDC, and Pulumi Deployments'
---

# CI/CD Pipelines, OIDC, and Pulumi Deployments

![CI/CD and Pulumi Deployments workflow showing PR previews, main branch deployments, scheduled drift checks, OIDC token exchange, and stack locking.](../../images/diagram-pulumi-cicd-deployments.svg)

Running `pulumi up` from a laptop works early on, but production teams need every infrastructure change to pass through pull request review, automated policy checks, and an audited pipeline. At the same time, storing static cloud keys in CI repository secrets creates a high-value target.

Modern Pulumi CI/CD combines **PR previews**, **serialized `main` deployments**, **OIDC federation** (zero static secrets), and **scheduled drift detection**—either on your existing GitHub Actions / GitLab CI runners or on **Pulumi Deployments** managed runners.

## Pull Request Previews vs. `main` Deployments

A safe infrastructure pipeline separates *planning* from *applying*:

- **On Pull Request**: Run `pulumi preview` (never `up`), post the resource diff as a PR comment, and fail if CrossGuard policies or tests fail.
- **On Merge to `main`**: Run `pulumi up --yes`, guarded by a concurrency lock so two merges never race on the same stack.

### Concurrency Locks and Ephemeral PR Stacks

Pulumi backends lock a stack while `up` is in progress, causing a second concurrent job to fail with a lock error. Configure your CI platform's concurrency group per stack so queued merges wait cleanly instead of failing.

For feature branches that need live integration environments, spin up **ephemeral PR stacks** (`pr-<number>`) on `pull_request` `opened`/`synchronize` and tear them down (`pulumi destroy --yes && pulumi stack rm --yes`) on `pull_request` `closed`.

## Eliminating Static Keys with OIDC and ESC

With OpenID Connect, your CI runner exchanges a short-lived signed JWT from GitHub or GitLab directly for a Pulumi Cloud token and/or cloud provider IAM credentials:

```text
GitHub Actions / GitLab CI
   │  (1) Requests signed OIDC JWT
   ▼
CI OIDC Provider ──(2) JWT──▶ Pulumi Cloud / ESC ──(3) OIDC──▶ AWS / GCP / Azure STS
                                      │
                                      ▼
                        Short-lived credentials injected into runner
```

When your stack binds a [Pulumi ESC](02-pulumi-esc.md) environment with `fn::open::aws-login`, `gcp-login`, or `azure-login`, the CI workflow only needs to authenticate to Pulumi Cloud via `pulumi/auth-actions@v1` (or `PULUMI_ACCESS_TOKEN` via OIDC); ESC handles cloud credential minting automatically.

> [!IMPORTANT]
> Restrict your cloud IAM role's OIDC trust policy to specific repository branches or environments (for example, `repo:my-org/infra:ref:refs/heads/main` for `prod` roles), so pull requests from forks cannot assume production permissions.

## GitHub Actions Production Template

This workflow uses `pulumi/auth-actions@v1` for OIDC authentication to Pulumi Cloud and `pulumi/actions@v6` to preview on pull requests and apply on `main`.

```yaml
# .github/workflows/pulumi.yml
name: Pulumi Infrastructure

on:
  pull_request:
    branches: [main]
  push:
    branches: [main]

permissions:
  id-token: write
  contents: read
  pull-requests: write

concurrency:
  group: pulumi-${{ github.ref }}
  cancel-in-progress: false

jobs:
  infra:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
          cache: pip

      - run: pip install -r requirements.txt

      - name: Authenticate to Pulumi Cloud via OIDC
        uses: pulumi/auth-actions@v1
        with:
          organization: my-org
          requested-token-type: urn:pulumi:token-type:access_token:organization

      - name: Pulumi Preview (PR)
        if: github.event_name == 'pull_request'
        uses: pulumi/actions@v6
        with:
          command: preview
          stack-name: my-org/platform/prod
          comment-on-pr: true
          github-token: ${{ secrets.GITHUB_TOKEN }}

      - name: Pulumi Up (main)
        if: github.event_name == 'push' && github.ref == 'refs/heads/main'
        uses: pulumi/actions@v6
        with:
          command: up
          stack-name: my-org/platform/prod
```

Setting `cancel-in-progress: false` under `concurrency` ensures an in-flight `pulumi up` is never killed mid-apply by a subsequent commit.

## GitLab CI Production Template

In GitLab CI, use `id_tokens` for OIDC exchange and `resource_group` to serialize stack updates across pipelines:

```yaml
# .gitlab-ci.yml
stages:
  - preview
  - deploy

default:
  image: pulumi/pulumi-python:latest
  before_script:
    - pip install -r requirements.txt

variables:
  PULUMI_STACK: "my-org/platform/prod"

.pulumi_oidc:
  id_tokens:
    PULUMI_OIDC_TOKEN:
      aud: https://api.pulumi.com/oidc
  before_script:
    - pip install -r requirements.txt
    - |
      export PULUMI_ACCESS_TOKEN=$(curl -sS -X POST https://api.pulumi.com/api/oauth/token \
        -d "grant_type=urn:ietf:params:oauth:grant-type:token-exchange" \
        -d "audience=urn:pulumi:org:my-org" \
        -d "subject_token_type=urn:ietf:params:oauth:token-type:id_token" \
        -d "subject_token=${PULUMI_OIDC_TOKEN}" \
        -d "scope=organization" | jq -r '.access_token')

preview:
  extends: .pulumi_oidc
  stage: preview
  script:
    - pulumi preview --stack "$PULUMI_STACK" --non-interactive
  rules:
    - if: '$CI_PIPELINE_SOURCE == "merge_request_event"'

deploy:
  extends: .pulumi_oidc
  stage: deploy
  resource_group: pulumi-prod
  script:
    - pulumi up --stack "$PULUMI_STACK" --yes --non-interactive
  rules:
    - if: '$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH'
```

## Scheduled Drift Detection

Out-of-band console edits can go unnoticed for weeks unless you poll for drift on a schedule. Pair a `schedule` trigger with `pulumi refresh --expect-no-changes` (see [State Surgery, Import, Drift, and Terraform Conversion](04-state-surgery-import-and-drift.md)):

```yaml
# .github/workflows/drift-check.yml
name: Nightly Drift Detection

on:
  schedule:
    - cron: "0 6 * * *"
  workflow_dispatch:

permissions:
  id-token: write
  contents: read

jobs:
  drift:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install -r requirements.txt

      - uses: pulumi/auth-actions@v1
        with:
          organization: my-org
          requested-token-type: urn:pulumi:token-type:access_token:organization

      - name: Detect Drift
        run: pulumi refresh --stack my-org/platform/prod --expect-no-changes --non-interactive
```

If any live resource diverges from the stack checkpoint, the job fails and triggers your repository's failure notifications.

## Pulumi Deployments

**Pulumi Deployments** removes the need to maintain CI runner YAML at all. Pulumi Cloud provisions managed, ephemeral runners that watch your Git repository, execute `preview` on PRs, run `up` on merge, and execute scheduled drift checks or TTL-based stack destruction.

### Key Capabilities

- **Git Push-to-Deploy**: Links a stack directly to a repository branch and directory.
- **Review Stacks**: Automatically creates ephemeral stacks for every pull request and destroys them when the PR closes.
- **Scheduled Drift Detection & Remediation**: Periodically runs `refresh` and optionally triggers `up` to revert unauthorized manual changes automatically.
- **Deployment Settings**: Stored alongside your stack or managed via the CLI (`pulumi deployment settings`) or REST API.

```bash
# Configure deployment settings from a Git repo and branch
pulumi deployment settings init --stack my-org/platform/prod
pulumi deployment run up --stack my-org/platform/prod
```

> [!TIP]
> Use **Pulumi Deployments** when you want turnkey GitOps, drift remediation, and Review Stacks without maintaining GitHub Actions or GitLab CI glue. Use **GitHub Actions / GitLab CI** when your pipeline must run inside a private VPC runner with access to internal package registries or private Kubernetes APIs (or use self-hosted Pulumi Deployment Agents inside your VPC).

## Related Chapters

- [Automation API: drive pulumi up from Python](01-automation-api.md)
- [Pulumi ESC: environments, secrets, and dynamic credentials](02-pulumi-esc.md)
- [CrossGuard: Policy as Code in Python and OPA](03-crossguard-policy-as-code.md)
- [State Surgery, Import, Drift, and Terraform Conversion](04-state-surgery-import-and-drift.md)
