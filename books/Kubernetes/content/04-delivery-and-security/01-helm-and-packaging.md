# Helm and application packaging

## Treat the registry as part of the release pipeline

Build an image once from reviewed source, scan it, assign an immutable digest, and promote that same artifact through environments. A private registry such as Harbor can provide project boundaries, replication, retention, and image policy, but it becomes another critical service: back it up, protect its credentials, and test pulls from cluster nodes before relying on it during an incident.

Keep CI responsible for producing and publishing artifacts, while GitOps updates the desired image and Helm values. This avoids a pipeline that has to hold broad cluster credentials simply to deploy. The [Harbor-on-Kubernetes walkthrough](https://freedium-mirror.cfd/medium.com/@salwan.mohamed/harbor-on-kubernetes-building-your-enterprise-container-registry-from-zero-to-production-part-1-3-122018da35a3) is an example of a registry operated as a cluster service.

## Promote charts through the same review path as code

In CI, validate chart structure, render the exact values for each environment, and compare the rendered resources before packaging a release. Keep chart and application versions distinct, pin dependencies, and publish the artifact to a registry with a retention and access policy. GitOps can then promote a known chart version by changing a reviewed value in the environment repository instead of running an untracked production command.

Helm commands such as `list`, `history`, `status`, `template`, and `rollback` are useful for investigation, but they should agree with the system that owns desired state. If Argo CD manages a release, fix the source and let reconciliation converge; a manual rollback can be immediately undone by GitOps. The [Helm CI/CD workflow](https://freedium-mirror.cfd/medium.com/@niteshthakur498/helm-in-ci-cd-automating-deployments-versioning-releases-and-handing-off-to-gitops-f331db93d149), [Helm practices overview](https://freedium-mirror.cfd/user-cube.medium.com/helm-best-practices-2025-what-changed-with-helm-4-and-what-you-should-know-b6d3065fb6e1), and [command reference](https://freedium-mirror.cfd/medium.com/write-a-catalyst/50-essential-helm-commands-complete-guide-with-examples-history-architecture-real-life-1de3bb8071f1) provide worked examples.

Helm packages Kubernetes resources into charts and renders them with values supplied for an installation. It can reduce copy-and-paste across environments, but a chart becomes another API that operators must understand and maintain.

## Keep chart interfaces small

Expose values that represent real configuration choices. Avoid a chart with hundreds of loosely related toggles or hidden defaults that change the application's security posture. Use `values.schema.json` to validate supported inputs and keep example values close to the chart.

Pin chart and image versions in a release process. `helm template` renders resources locally for inspection, while `helm lint` catches chart structure issues. Compare the rendered manifests between environments before promotion.

## Handle lifecycle deliberately

Hooks can run migration or cleanup jobs, but their ordering and retry behavior must be understood. Prefer explicit Jobs and application lifecycle mechanisms when they are easier to observe. Keep secrets out of committed values files; reference an external secret controller or provide them through a protected deployment channel.

Chart dependencies and OCI registries make distribution convenient, but they add supply-chain inputs. Pin versions, verify provenance where available, and mirror dependencies for restricted or air-gapped environments. A chart is source code for cluster resources and should receive the same review as application code.

A good Helm command reference should be organized around the release lifecycle: inspect repository and chart metadata, render templates, install or upgrade with explicit values, inspect the resulting release, and roll back only after checking stateful changes. Memorizing flags matters less than knowing which command is read-only and which changes cluster state. Keep the [Helm command guide](https://medium.com/write-a-catalyst/50-essential-helm-commands-complete-guide-with-examples-history-architecture-real-life-1de3bb8071f1) beside the official Helm documentation when checking version-specific syntax.
