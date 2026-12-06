---
title: GitOps vs Other Ops
---

# GitOps vs Other Ops

Operational methodologies—DevOps, Infrastructure as Code (IaC), ChatOps, AIOps, and Platform Engineering—solve distinct layers of the software delivery lifecycle. GitOps is not a replacement for them; it is a specific operating model for continuous state reconciliation using version control as the single source of truth. Understanding where each paradigm starts and ends prevents teams from forcing GitOps onto problems it was not designed to solve.

## Comparing Operational Paradigms

| Methodology | Primary Focus | Execution Mechanism | Source of Truth | Relationship to GitOps |
| :--- | :--- | :--- | :--- | :--- |
| **DevOps** | Cultural and organizational alignment between dev and ops | Shared ownership, CI/CD, telemetry | Varies by team | GitOps is a concrete implementation of DevOps delivery practices |
| **Infrastructure as Code (IaC)** | Defining cloud/compute resources declaratively (OpenTofu, Terraform, Crossplane) | CLI/CI run (`tofu apply`) or controller loop | HCL/YAML files (plus remote state file) | IaC defines *what* to provision; GitOps automates *reconciling* it continuously |
| **ChatOps** | Triggering and inspecting ops workflows from Slack/Teams | Chat bots executing API calls or CI jobs | Chat commands / bot plugins | ChatOps triggers or reports on GitOps (for example, PR approvals or drift alerts) |
| **Platform Engineering / IDP** | Providing self-service golden paths via an Internal Developer Platform | Portals, Backstage templates, orchestrators | Platform catalog + backing Git repos | GitOps is the execution engine behind modern IDPs |
| **AIOps** | Anomaly detection, root-cause correlation, automated remediation | ML/LLM pipelines over logs, metrics, and traces | Observability telemetry streams | AIOps detects incidents and can propose GitOps PRs; it should not mutate prod directly |

## GitOps and Infrastructure as Code (IaC)

Traditional IaC tools like Terraform and OpenTofu are **declarative** in syntax, but **imperative** in execution: an engineer or CI runner must invoke `tofu apply` for state changes to happen. Between runs, out-of-band console edits remain undetected.

Combining IaC with GitOps closes that drift gap in two ways:

1. **Kubernetes-native IaC controllers**: Tools like Crossplane, AWS ACK, and Azure ASO model cloud resources (RDS databases, S3 buckets, IAM roles) as Kubernetes Custom Resources. Flux or Argo CD reconciles those CRs from Git, and the cloud controller reconciles the actual cloud APIs continuously.
2. **GitOps-driven OpenTofu/Terraform**: Controllers such as Flux's `tofu-controller` (or Atlantis/Spacelift for PR-driven workflows) run `plan` and `apply` inside a reconciliation loop, detecting cloud drift and alerting or auto-correcting from Git.

> [!NOTE]
> Even with GitOps managing OpenTofu, cloud APIs have eventual consistency, rate limits, and destructive state transitions (such as recreating a database on subnet change) that make blind auto-apply dangerous. Use `plan`-only drift detection in production and require human approval before applying destructive infrastructure plans.

## GitOps and Platform Engineering (IDPs)

In 2025–2026 platform architectures, developers rarely hand-author raw Kubernetes YAML or Flux `Kustomization` objects. Instead, an Internal Developer Platform (IDP) exposes a self-service catalog or CLI:

```text
Developer Portal / CLI
       │
       ▼  (scaffolds service + opens PR)
Environment Git Repo (Single Source of Truth)
       │
       ▼  (continuous reconciliation)
GitOps Controller (Flux / Argo CD) ──► Kubernetes & Cloud APIs
```

The portal does not call `kubectl apply` directly. It commits high-level application descriptors (for example, Score specs, Helm values, or Crossplane Claims) into the environment Git repository. GitOps remains the immutable audit log and reconciliation engine underneath the developer experience.

## GitOps and AIOps / ChatOps

- **ChatOps**: Using Slack bots to run `/deploy prod` Imperatively bypasses Git history and creates unrecorded state transitions. In a GitOps-aligned ChatOps workflow, a bot command opens or merges a Git PR, or triggers a `flux reconcile` sync, while notifications stream controller events back into `#ops-alerts`.
- **AIOps**: Automated remediation agents should never execute `kubectl delete pod` or `kubectl patch` in production without leaving a trace. Instead, an AIOps agent should open a pull request to adjust HPA limits or roll back a commit, letting standard GitOps policy checks and controllers apply the change safely.

## Failure Modes at Paradigm Boundaries

### Mixing Imperative IaC Scripts with GitOps Controllers

Running a Terraform script that provisions a Kubernetes cluster *and* installs Helm charts via the Terraform `helm` provider, while Flux also manages charts in the same cluster, creates dual ownership. Both tools fight over the same resource annotations and labels. Draw a crisp boundary: Terraform/OpenTofu provisions the cluster, VPC, and the bootstrap GitOps controller; the GitOps controller owns everything inside the cluster thereafter.

### Treating an IDP Database as the Source of Truth

If an Internal Developer Platform stores environment state in its own PostgreSQL database and pushes directly to clusters, Git falls out of sync with reality. Always make the IDP write to Git and read status back from the GitOps controller.

> [!TIP]
> When adopting Platform Engineering, keep the Git repository human-readable and diffable. If your IDP generates 2,000 lines of opaque YAML per microservice, code review on promotion PRs becomes rubber-stamping.

## Related Chapters

- [Push vs. Pull Deployment Models](04-push-vs-pull.md)
- [When to Use GitOps](08-when-to-use-gitops.md)
- [Environment Repositories](05-environment-repos.md)
