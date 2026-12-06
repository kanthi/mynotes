---
title: When to Use GitOps
---

# When to Use GitOps

GitOps provides strong guarantees around auditability, drift prevention, and reproducible recovery, but it also introduces controller infrastructure, repository structure overhead, and eventual consistency semantics. Adopting GitOps where its strengths match your operational profile pays immediate dividends; forcing it onto workloads that require synchronous imperative execution or lack declarative APIs creates unnecessary friction.

## Ideal Fit: Where GitOps Excels

GitOps delivers the highest return when your target systems expose declarative, idempotent APIs and you operate across multiple environments or clusters:

- **Multi-environment Kubernetes fleets**: Managing `dev`, `staging`, and multi-region `prod` clusters where configuration parity, drift detection, and consistent policy enforcement are mandatory.
- **Regulated and audit-heavy industries**: Financial, healthcare, and government workloads requiring a cryptographic, tamper-evident log of every production state change, who approved it, and when it reconciled.
- **High-frequency microservice delivery**: Teams deploying dozens of times per day who need `git revert` rollbacks and decoupled CI/CD pipelines without exposing cluster credentials to CI runners.
- **Edge, IoT, and air-gapped environments**: Distributed clusters behind NATs or firewalls that cannot accept inbound CI connections and must pull signed OCI or Git artifacts autonomously.

## Poor Fit: Where GitOps Adds Friction Without Value

Not every workload belongs behind a Git reconciliation loop. Avoid or defer GitOps in these scenarios:

- **Single-developer prototypes or throwaway sandboxes**: If one engineer iterates on a local `kind` or `minikube` cluster or a single PaaS app, committing and waiting for a controller loop slows down experimentation compared to `kubectl apply` or `skaffold dev`.
- **Imperative, one-shot operational tasks**: Database backups, ad-hoc data migrations, cache flushes, or incident diagnostics are procedural actions, not desired steady-state declarations. While Kubernetes `Job` resources can be triggered via GitOps, purely ephemeral operational commands belong in CLI tools or runbook runners.
- **Systems without declarative, convergent APIs**: Legacy bare-metal appliances, stateful snowflakes configured via interactive SSH wizards, or third-party SaaS tools without Terraform/Crossplane providers cannot be reconciled cleanly from Git.
- **Ultra-low-latency synchronous orchestration**: Workloads that require strict step-by-step synchronous callbacks (for example, coordinate A -> wait for external hardware signal -> mutate B -> rollback A within milliseconds) are awkward to model as eventually-consistent controller loops.

> [!IMPORTANT]
> GitOps is **eventually consistent**, not synchronous. When you merge a commit, the controller reconciles it on the next poll or webhook event. If your workflow requires blocking until a deployment finishes before the next step executes, you must poll controller readiness explicitly (for example, `flux wait` or Argo CD sync status checks).

## Decision Matrix

| Criterion | Strong GitOps Candidate | Reconsider / Defer GitOps |
| :--- | :--- | :--- |
| **Target Runtime** | Kubernetes, declarative cloud APIs (Crossplane/ACK) | Legacy SSH-managed VMs, proprietary appliances |
| **Cluster Count** | 2+ environments or multi-cluster fleets | Single ephemeral dev box |
| **Deployment Cadence** | Daily or continuous releases | Quarterly manual appliance upgrades |
| **Compliance Need** | Strict audit trail, SOC2/ISO/PCI change control | No audit or multi-user governance requirements |
| **Team Readiness** | Comfortable with Git workflows, YAML/Kustomize/Helm | No Git discipline; routine manual hotfixes in prod |

## Prerequisites Before Adopting GitOps

Attempting GitOps before establishing foundational engineering practices leads to stalled rollouts:

1. **Declarative packaging**: Workloads must already be packaged as clean Kubernetes manifests, Kustomize overlays, or Helm charts—not imperative `bash` scripts wrapping `kubectl create`.
2. **Externalized secrets strategy**: You need SOPS, Sealed Secrets, or External Secrets Operator ready on day one so plaintext credentials never enter Git.
3. **Observability for reconciliation**: Because deployments become asynchronous, teams must monitor controller health (`gotk_reconcile_condition` in Flux or `argocd_app_info` in Argo CD) and route reconciliation failures to Slack or PagerDuty.

## Failure Modes of Premature Adoption

### "GitOps-Washing" Imperative Scripts

Teams sometimes wrap imperative `bash` scripts inside Kubernetes `Job` manifests or Helm hooks and declare the system "GitOps." Because `Job` resources are immutable and non-convergent, re-running or rolling back the commit fails or leaves orphaned side effects. True GitOps requires idempotent, declarative resources.

### Invisible Failures Due to Missing Alerts

In a push pipeline, a failed `kubectl apply` turns the CI job red immediately. In pull-based GitOps, a bad commit merges green in Git, and the failure happens asynchronously inside the cluster controller. Without alerting on controller `Ready=False` conditions, broken deployments can sit unnoticed for hours.

> [!TIP]
> Start small: adopt GitOps first for **cluster-level platform add-ons** (cert-manager, ingress, monitoring, network policies) where drift is most dangerous, then onboard application teams once secret management and PR validation are proven.

## Related Chapters

- [Deploy Faster, Recover Faster](03-benefits.md)
- [GitOps vs Other Ops](07-gitops-vs-other-ops.md)
- [Theory: Flux is a Set of Controllers that Watch Git](../02-flux-quickstart/00-theory.md)
