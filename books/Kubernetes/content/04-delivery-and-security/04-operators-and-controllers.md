# Operators and custom resources

## Build an operator around a stable API

An operator is useful when a workload needs repeatable domain-specific actions such as initialization, backup, upgrade, or repair. Model the desired state in a small custom resource, validate its fields, and make reconciliation safe to repeat. Report progress and failure through conditions and events rather than requiring users to inspect controller logs for every state change. Keep finalizers limited to cleanup the controller can actually complete, or deletion can remain stuck when a dependency disappears.

Before writing a custom controller, check whether a maintained operator or a simpler Helm chart and Job already cover the lifecycle. Kubebuilder scaffolds API and controller code, but it does not decide the operational contract. The [Kubebuilder book](https://book.kubebuilder.io/), [operator patterns overview](https://freedium-mirror.cfd/medium.com/devops-ai-decoded/top-10-kubernetes-operators-for-automating-production-workloads-7159311c66d6), and [Kubebuilder operator book overview](https://freedium-mirror.cfd/medium.com/curious-devs-corner/kubernetes-operators-kubebuilder-guide-6b97e90c14f7) are references for implementation and comparison.

An operator extends Kubernetes with a custom resource definition and a controller that reconciles instances of that resource. It is justified when a domain has repeatable lifecycle operations that benefit from an API; it is not automatically the right way to wrap every application chart.

## Design a clear API

Define a small desired-state schema with validation and defaults. Keep status separate from spec and report conditions that explain whether the resource was accepted, progressing, or blocked. Make versioning and conversion behavior part of the API design before external users depend on it.

## Make reconciliation idempotent

![Kubernetes operator reconciliation loop](../../images/diagram-k8s-operator-reconcile-loop.svg)

A controller may see the same event many times or retry after a partial failure. Reconcile should safely converge when rerun. Use owner references where garbage collection is correct, handle deletion explicitly for external resources, and retry conflicts by rereading current state.

Kubebuilder scaffolds common APIs and controller patterns, while controller-runtime provides caches, clients, and work queues. Generated code does not remove the need to test business logic. Unit-test translation and policy functions, then run integration tests against a real API server for admission and lifecycle behavior.

Limit the controller's RBAC to what it needs, instrument reconcile duration and errors, and document how an operator upgrade affects existing custom resources. A reliable operator exposes its progress rather than hiding it in logs.

## Learn the operator lifecycle from a small API

A Kubernetes operator couples a custom resource definition with a controller that observes desired state and reconciles dependent resources. Kubebuilder scaffolds the API types, generated deep-copy code, manifests, and controller test structure; it does not decide the API contract or recovery behavior for you. Start with a narrow resource, define validation and status conditions, and test repeated reconciliation, partial failure, and deletion before adding more fields. The [Kubebuilder book](https://book.kubebuilder.io/) is the primary reference for the project layout and workflow. A [Kubebuilder operator book overview](https://medium.com/curious-devs-corner/kubernetes-operators-kubebuilder-guide-6b97e90c14f7) outlines the learning path from API design through controller behavior.
