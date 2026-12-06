---
title: 'Hands-On: Bitbucket Cloud'
---

# Hands-On: Bitbucket Cloud

A production-ready Bitbucket Cloud workflow combines isolated SSH identity, declarative repository setup via the REST API v2.0, container-native CI/CD in `bitbucket-pipelines.yml`, and keyless cloud deployments using OpenID Connect (OIDC). Every step below uses standard `git`, `curl`, `jq`, and valid Bitbucket Cloud configurations.

## 1. SSH Identity and Multi-Workspace Configuration

Bitbucket Cloud identifies the user or workspace by the SSH key presented during the handshake, not by the `git@bitbucket.org` username. If you use separate SSH keys for work and personal workspaces, map distinct host aliases in `~/.ssh/config` so `git` never presents the wrong key first.

```text
# ~/.ssh/config
Host bitbucket.org-work
  HostName bitbucket.org
  User git
  IdentityFile ~/.ssh/id_ed25519_work
  IdentitiesOnly yes
```

Verify the handshake before cloning:

```bash
ssh -T git@bitbucket.org-work
# Expected output: authenticated via ssh key.
# You can use git to connect to Bitbucket. Shell access is disabled
```

## 2. Provisioning a Repository and Protections via REST API

Create a repository inside an existing workspace and project, then enable a **Repository Access Token** in the UI (`Repository settings → Access tokens`) or use a Workspace/Project Access Token (`BB_TOKEN`) to automate setup.

```bash
#!/usr/bin/env bash
set -euo pipefail

WORKSPACE="${BB_WORKSPACE:?Set BB_WORKSPACE}"
PROJECT_KEY="${BB_PROJECT_KEY:?Set BB_PROJECT_KEY}"
REPO_SLUG="service-payments"
TOKEN="${BB_TOKEN:?Set BB_TOKEN}"

# Create private repository under the target project
curl -sfS -X POST \
  "https://api.bitbucket.org/2.0/repositories/${WORKSPACE}/${REPO_SLUG}" \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d "{
    \"scm\": \"git\",
    \"is_private\": true,
    \"project\": {\"key\": \"${PROJECT_KEY}\"},
    \"mainbranch\": {\"name\": \"main\"}
  }" | jq '{full_name, mainbranch: .mainbranch.name, links: .links.clone}'
```

Clone using the `bitbucket.org-work` SSH alias and initialize a minimal Go service so the pipeline has real code to test and build:

```bash
git clone "git@bitbucket.org-work:${WORKSPACE}/${REPO_SLUG}.git"
cd "$REPO_SLUG"
git checkout -b main
```

## 3. Writing a Production `bitbucket-pipelines.yml`

Bitbucket Pipelines reads `/bitbucket-pipelines.yml` from the repository root. A production pipeline separates fast PR validation (`pull-requests`) from protected branch deployments (`branches.main`), caches dependencies, and uses **OIDC** (`oidc: true`) to obtain short-lived AWS/GCP/Azure credentials without storing static secrets.

```yaml
image: golang:1.24-alpine

definitions:
  caches:
    gomod: /go/pkg/mod
  steps:
    - step: &test-step
        name: Unit Tests and Vet
        caches:
          - gomod
        script:
          - go vet ./...
          - go test -race -coverprofile=coverage.out ./...
        artifacts:
          - coverage.out

    - step: &lint-step
        name: Static Analysis
        image: golangci/golangci-lint:v1.64-alpine
        caches:
          - gomod
        script:
          - golangci-lint run ./...

pipelines:
  pull-requests:
    '**':
      - parallel:
          - step: *test-step
          - step: *lint-step

  branches:
    main:
      - parallel:
          - step: *test-step
          - step: *lint-step
      - step:
          name: Build and Push Container
          services:
            - docker
          size: 2x
          caches:
            - docker
          oidc: true
          script:
            - apk add --no-cache aws-cli
            - export AWS_ROLE_ARN="$AWS_OIDC_ROLE_ARN"
            - export AWS_WEB_IDENTITY_TOKEN_FILE="/tmp/oidc-token"
            - echo "$BITBUCKET_STEP_OIDC_TOKEN" > "$AWS_WEB_IDENTITY_TOKEN_FILE"
            - aws ecr get-login-password --region us-east-1 | docker login --username AWS --password-stdin "$ECR_REGISTRY"
            - docker build -t "${ECR_REGISTRY}/service-payments:${BITBUCKET_COMMIT:0:8}" .
            - docker push "${ECR_REGISTRY}/service-payments:${BITBUCKET_COMMIT:0:8}"
      - step:
          name: Deploy to Staging
          deployment: staging
          oidc: true
          script:
            - echo "Deploying ${BITBUCKET_COMMIT:0:8} to staging"
      - step:
          name: Deploy to Production
          deployment: production
          trigger: manual
          oidc: true
          script:
            - echo "Promoting ${BITBUCKET_COMMIT:0:8} to production"
```

### Key Pipeline Mechanics

- **`parallel` blocks:** Run unit tests and linters concurrently, cutting PR feedback time to the slowest single step.
- **`size: 2x`:** Allocates 8 GB total RAM to the step (allowing `docker` service memory to be raised above the 1 GB default via `definitions.services.docker.memory: 3072` when building larger images).
- **`oidc: true`:** Injects `$BITBUCKET_STEP_OIDC_TOKEN`, signed by Bitbucket's OIDC issuer (`https://api.bitbucket.org/2.0/workspaces/<workspace>/pipelines-config/identity/oidc`), into the step environment.
- **`deployment:` and `trigger: manual`:** Binds the step to Bitbucket's Deployment dashboard, enforces environment-scoped variables, and pauses production promotion until an authorized engineer clicks **Deploy**.

> [!TIP]
> Always restrict deployment environment permissions (`Repository settings → Deployments → Production → Only admins / specific branches`) so a feature branch cannot read production secrets even if someone modifies `bitbucket-pipelines.yml` on a PR.

## 4. Opening and Inspecting Pull Requests via API

After pushing a feature branch (`git push -u origin feat/add-healthcheck`), create and inspect a pull request directly from the terminal:

```bash
# Open a pull request
PR_ID=$(curl -sfS -X POST \
  "https://api.bitbucket.org/2.0/repositories/${WORKSPACE}/${REPO_SLUG}/pullrequests" \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{
    "title": "feat: add /healthz endpoint",
    "source": {"branch": {"name": "feat/add-healthcheck"}},
    "destination": {"branch": {"name": "main"}},
    "close_source_branch": true
  }' | jq -r '.id')

echo "Created PR #${PR_ID}"

# Poll commit build statuses on the PR
curl -sfS \
  "https://api.bitbucket.org/2.0/repositories/${WORKSPACE}/${REPO_SLUG}/pullrequests/${PR_ID}/statuses" \
  -H "Authorization: Bearer ${TOKEN}" \
  | jq '.values[] | {name, state, url}'
```

## 5. Production Failure Modes and Debugging

| Symptom | Underlying Cause | Fix |
| :--- | :--- | :--- |
| `Container 'docker' exceeded memory limit` | Default `1x` step gives the Docker daemon only 1 GB RAM | Add `size: 2x` (or `4x`) and configure `definitions.services.docker.memory` |
| `InvalidIdentityToken` during OIDC `aws sts` call | IAM trust policy `aud` claim does not match Workspace UUID | Copy exact `Audience` and `Identity Provider URL` from Workspace OIDC settings |
| `git describe --tags` or SonarQube fails on shallow history | Bitbucket Pipelines defaults to `clone: depth: 50` | Set `clone: depth: full` globally or per-step when full DAG history is required |
| `Permission denied (publickey)` on second workspace | SSH agent offers personal key before work key; Bitbucket stops after first valid key match | Add `IdentitiesOnly yes` and separate `Host` aliases in `~/.ssh/config` |
| YAML anchor fails across pipeline sections | Anchor defined inside `pipelines` instead of top-level `definitions` | Place reusable steps under `definitions.steps` before referencing `*alias` |
