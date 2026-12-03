---
unnumbered: true
---

# DevOps with Pulumi

Infrastructure-as-code tools either invent a domain-specific language to describe cloud graphs or embed infrastructure declarations inside a general-purpose programming language. Pulumi takes the second path and pairs it with a language-agnostic gRPC deployment engine, typed resource providers, and an explicit state graph.

This book covers Pulumi from first-principles engine mechanics to production platform engineering using Python 3.12+, `uv`, and the Pulumi CLI v3.x.

## Scope and engineering focus

The material progresses from core engine behavior to multi-team platform workflows:

- **Engine and state foundations**: How the language host, deployment engine, and provider plugins communicate over gRPC; how URNs, `Input`/`Output` futures, and state snapshots control diffs and replacements.
- **Software engineering practices for infrastructure**: Unit testing resource graphs in memory without network calls, encapsulating organizational defaults in `ComponentResource` classes, and managing per-stack configuration and encrypted secrets.
- **Operational workflows**: Embedding Pulumi inside Python services with the Automation API, centralizing dynamic credentials and config with Pulumi ESC, enforcing guardrails with CrossGuard policy-as-code, repairing state drift, and structuring CI/CD pipelines.
- **Providers and platforms**: Managing Kubernetes manifests and Helm charts, designing cross-cloud patterns across AWS, GCP, and Azure, and authoring Multi-Language Component Packages (MLCs) consumable from Python, TypeScript, Go, and .NET.

> [!NOTE]
> Code examples target Python 3.12+ managed with `uv` and Pulumi CLI v3.x. Python type annotations and modern standard-library features are used throughout.

## Prerequisites

Install the following tools locally before working through the labs:

| Tool | Minimum Version | Purpose |
| :--- | :--- | :--- |
| Python | 3.12 | Runtime for Pulumi programs, unit tests, and Automation API scripts |
| `uv` | 0.4+ | Virtual environment management, dependency resolution, and script execution |
| Pulumi CLI | 3.x | Deployment engine, state management, preview/up/destroy lifecycle |

Verify the local toolchain in a shell:

```bash
python3 --version
uv --version
pulumi version
```

## Zero-cloud-cost local lab philosophy

Every core concept—resource registration, dependency resolution, `Output` resolution, secret encryption, state exports, Automation API orchestration, and policy evaluation—can be exercised locally without spending money on a cloud provider or creating a Pulumi Cloud account.

Local labs rely on three mechanisms:

1. **Local state backend**: Running `pulumi login --local` stores encrypted stack checkpoints under `~/.pulumi` on the local filesystem.
2. **Zero-cost local providers**: Providers such as `pulumi_random` execute real provider gRPC plugins (`Check`, `Diff`, `Create`, `Update`, `Delete`) entirely in memory and on disk, producing authentic state files and URNs with no remote API calls.
3. **In-memory mocks**: `pulumi.runtime.set_mocks` intercepts `register_resource` and `call` RPCs during `pytest` runs, allowing fast validation of resource topology, tags, and invariants.

> [!TIP]
> When switching between a local filesystem backend and Pulumi Cloud, check the active backend with `pulumi whoami -v` before running `pulumi preview` or `pulumi up`.

## Book map

| Part | Chapter | Focus |
| :--- | :--- | :--- |
| Introduction | [What Pulumi is (and is not)](content/00-intro/01-overview.md) | Desired-state reconciliation, gRPC engine protocol, URNs, native vs bridged providers, and local inspection |
| Foundations | [Getting started locally](content/01-foundations/01-getting-started.md) | Local backend setup, `uv` project layout, and first `pulumi_random` deployment |
| Foundations | [Projects and stacks](content/01-foundations/02-projects-and-stacks.md) | `Pulumi.yaml`, stack isolation, stack references, and environment promotion |
| Foundations | [Configuration and secrets](content/01-foundations/03-configuration-and-secrets.md) | Typed config, secret providers, ciphertext in `Pulumi.<stack>.yaml`, and rotation |
| Foundations | [Inputs and outputs](content/01-foundations/04-inputs-and-outputs.md) | Asynchronous `Input[T]` and `Output[T]`, `apply`, `all`, and implicit dependency edges |
| Foundations | [Unit testing with mocks](content/01-foundations/05-unit-testing-with-mocks.md) | In-memory `Mocks` subclasses, `pytest` fixtures, and verifying resource properties |
| Foundations | [Component resources](content/01-foundations/06-component-resources.md) | Grouping child resources, URN parenting, `register_outputs`, and reusable abstractions |
| Workflows | [Automation API](content/02-workflows/01-automation-api.md) | Driving `create_or_select_stack`, `preview`, `up`, and inline programs from Python |
| Workflows | [Pulumi ESC](content/02-workflows/02-pulumi-esc.md) | Hierarchical environments, dynamic OIDC credentials, and secret projection |
| Workflows | [CrossGuard policy-as-code](content/02-workflows/03-crossguard-policy-as-code.md) | Resource and stack policies, advisory vs mandatory enforcement, and local testing |
| Workflows | [State surgery, import, and drift](content/02-workflows/04-state-surgery-import-and-drift.md) | `pulumi refresh`, `pulumi import`, `aliases`, `protect`, and checkpoint repair |
| Workflows | [CI/CD and Pulumi Deployments](content/02-workflows/05-cicd-and-pulumi-deployments.md) | GitHub Actions preview/up workflows, OIDC authentication, and remote deployments |
| Providers & Platforms | [Kubernetes and Helm with Pulumi](content/03-providers-and-platforms/01-kubernetes-and-helm-with-pulumi.md) | Typed K8s resources, Helm v3/v4 releases, transformations, and readiness checks |
| Providers & Platforms | [Cloud patterns across AWS, GCP, and Azure](content/03-providers-and-platforms/02-cloud-patterns-aws-gcp-azure.md) | Multi-cloud networking, IAM boundaries, and provider-specific resource lifetimes |
| Providers & Platforms | [Multi-language component packages](content/03-providers-and-platforms/03-multi-language-component-packages.md) | Schema-driven MLCs, `ComponentProvider`, and distributing cross-language SDKs |
