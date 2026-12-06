---
title: GitLab Feature Set
---

# GitLab Feature Set

GitLab's feature surface spans source control, CI/CD orchestration, artifact registries, application security testing, and Kubernetes deployment management. Because the platform is licensed on an open-core model, understanding both the technical capabilities and the exact boundaries between **Free (CE/EE)**, **Premium**, and **Ultimate** is critical before designing an organization's workflow.

## Source Code Management and Merge Requests

GitLab organizes repositories under nested **Groups** and **Subgroups** (up to 20 levels deep), mirroring corporate org charts or service hierarchies. Permissions, CI/CD variables, runner pools, and compliance settings inherit down the group tree.

- **Merge Requests (MRs):** Support inline threaded discussions, suggested changes, commit-by-commit review, and `CODEOWNERS` enforcement.
- **Branch Protection and Push Rules:** Restrict who can push, force-push, or merge into protected branches, enforce signed commits, reject secrets or oversized files pre-receive, and validate commit message regexes.
- **Merge Trains (Premium+):** Speculatively test queued MRs stacked on top of each other so high-velocity `main` branches stay green without serializing merges one by one.
- **Stacked Diffs / Dependent MRs:** Native MR dependencies and `glab stack` workflows allow breaking large changes into reviewable, sequentially dependent MRs.

## CI/CD Pipelines and Runners

GitLab CI/CD is configured declaratively via `.gitlab-ci.yml` in the repository root and executed by **GitLab Runner** agents.

- **Directed Acyclic Graph (DAG) Execution:** Using `needs:`, jobs start as soon as their specific upstream dependencies finish rather than waiting for an entire stage barrier to clear.
- **Dynamic Parent-Child Pipelines:** A job can generate a YAML pipeline file at runtime (for example, computing changed packages in a monorepo) and trigger it as a child pipeline, keeping CI definitions proportional to actual changes.
- **CI/CD Catalog and Components:** Reusable, semantically versioned pipeline templates (`include: component:`) replace brittle copy-pasted YAML across repositories.
- **Environments and Deployment Approvals:** Pipelines declare target `environment:` blocks (`staging`, `production`) with URLs, review apps (auto-stopped when MRs close), freeze windows, and manual deployment approval gates (Premium+).

```yaml
# Example of a modern DAG + rule-driven job relationship
build:api:
  stage: build
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
    - if: $CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH
  script:
    - make build-api
  artifacts:
    paths:
      - bin/api
    expire_in: 1 day

test:api:
  stage: test
  needs: ["build:api"]
  script:
    - ./bin/api --self-test
```

> [!TIP]
> Prefer `rules:` over the legacy `only:`/`except:` keywords in all new pipelines. `rules:` evaluates conditions deterministically in order, supports `changes:` and `exists:` clauses, and avoids subtle duplicate-pipeline bugs on merge requests.

## Package, Container, and Artifact Registries

GitLab embeds native registries scoped to the project and group permission model, authenticating via `CI_JOB_TOKEN` without external credential management:

- **Container Registry:** OCI-compliant image registry with group-level cleanup policies and online garbage collection.
- **Language Package Registries:** Built-in endpoints for npm, Maven, Gradle, PyPI, Go modules, NuGet, Cargo, RubyGems, Helm charts, and Terraform modules.
- **Dependency Proxy:** Caches upstream container images (such as Docker Hub) locally inside the GitLab group to avoid external rate limits and speed up runner pulls.
- **Terraform / OpenTofu State:** Managed HTTP backend with state locking, encryption at rest, and versioned state history.

## DevSecOps, Compliance, and Governance

Security scanning runs as first-class CI jobs that emit standardized JSON reports (`artifacts: reports:`), surfacing findings directly inside the Merge Request diff widget rather than burying them in raw job logs:

- **Free Tier:** Secret Detection, SAST (Semgrep-based and language-specific analyzers), and basic Dependency/Container Scanning are available in Free.
- **Ultimate Tier:** Adds Vulnerability Management dashboards, MR security approval policies (blocking merges when new critical/high CVEs appear), DAST, Fuzz Testing, CycloneDX SBOM dependency lists, License Compliance policies, and Compliance Frameworks that enforce mandatory pipeline stages across regulated projects.

## Kubernetes Integration and Planning

- **GitLab Agent for Kubernetes (`agentk` + KAS):** Provides pull-based GitOps synchronization (via Flux integration), secure CI/CD tunnel access to private clusters without static `kubeconfig` secrets, and cluster resource dashboards inside the GitLab UI.
- **Planning and Metrics:** Includes Issues, Milestones, Kanban Issue Boards, Epics (Premium+), Roadmaps, Value Stream Analytics, and native DORA4 metrics (Deployment Frequency, Lead Time for Changes, Change Failure Rate, Time to Restore Service).

## Feature-Gating Traps

Teams adopting GitLab Free or CE often hit unexpected walls when scaling governance:

| Capability | Free / CE | Premium | Ultimate |
| :--- | :--- | :--- | :--- |
| Git, MRs, Issues, Basic CI/CD | Included | Included | Included |
| Multiple MR Approval Rules & `CODEOWNERS` Enforcement | No | Included | Included |
| Merge Trains & Group-Level Push Rules | No | Included | Included |
| Deployment Approval Gates & Protected Environments | No | Included | Included |
| SAST & Secret Detection (MR job output) | Included | Included | Included |
| Vulnerability Dashboards & Security Approval Policies | No | No | Included |
| Compliance Frameworks & Audit Event Streaming | No | No | Included |

> [!IMPORTANT]
> In Free/CE, `CODEOWNERS` files are parsed for display, but **enforcing** mandatory approvals from code owners and requiring multiple distinct approvers requires **Premium** or **Ultimate**. Verify your governance requirements before committing to a Free deployment.
