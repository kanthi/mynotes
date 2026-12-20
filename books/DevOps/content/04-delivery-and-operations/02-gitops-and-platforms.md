# GitOps and platform engineering

GitOps moves infrastructure and application desired state into versioned repositories and uses controllers to reconcile live systems. Platform engineering packages common paths so teams can deploy safely without learning every low-level detail of the underlying infrastructure.

## Define the source of truth

![GitOps pull-based reconciliation loop](../../images/diagram-devops-gitops-reconcile.svg)

Decide which repository or controller owns each resource. Avoid managing the same object imperatively and through GitOps at the same time. Pull-based agents can work well for networks that do not accept inbound management traffic, while push-based systems may fit a centralized release pipeline.

Use separate environments or promotion references with clear review rules. A successful sync proves that the controller applied the desired manifest, not that the application is healthy. Add readiness and service-level checks after deployment.

## Build a platform around paved paths

A useful internal platform provides supported templates, identity, observability, and deployment workflows. It should make the safe path easier without hiding important failure modes. Start with one repeated team task and measure how the platform changes lead time and support burden.

Infrastructure modules and templates need owners and versioning. Document how consumers upgrade and what compatibility guarantees exist. A platform that cannot explain its defaults becomes a second source of operational mystery.
