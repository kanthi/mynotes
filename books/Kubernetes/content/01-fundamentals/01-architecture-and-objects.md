# Architecture and the object model

The visual-first article [Most Kubernetes Tutorials Fail](https://medium.com/@thetechfusionist/most-kubernetes-tutorials-fail-this-one-builds-real-understanding-with-visuals-b3dd649356be) uses diagrams to introduce the system-level model; the learning path in this chapter turns that model into hands-on object and debugging practice.

The [zero-to-hero guide](https://medium.com/write-a-catalyst/%EF%B8%8F-understanding-kubernetes-k8s-from-zero-hero-e9298bad7bc5) offers another introduction to the resource model and control loop.

## Learn the control loop before the product catalog

I find the Kubernetes API easier to understand when I follow one workload from declaration to running process: a client submits an object, the API server validates and stores it, controllers notice the difference between desired and current state, the scheduler selects a node, and the kubelet asks the container runtime to start the Pod. Services, ConfigMaps, PVCs, and policy objects add behavior around that basic loop.

A useful practice sequence is to write a Pod, wrap it in a Deployment, expose it with a Service, add probes and resource requests, then observe a rollout and intentionally debug a failure. Only after that do I add ingress, persistent state, GitOps, and operators. The [Kubernetes basics crash course](https://freedium-mirror.cfd/aws.plainenglish.io/kubernetes-basics-crash-course-428c6092670c), [Kubernetes from scratch](https://freedium-mirror.cfd/medium.com/write-a-catalyst/kubernetes-from-scratch-8c936210904d), [architecture guide](https://freedium-mirror.cfd/medium.com/write-a-catalyst/kubernetes-architecture-clear-and-easy-to-memorize-571ac2c4310b), [beginner-friendly scaling guide](https://freedium-mirror.cfd/blog.devops.dev/kubernetes-explained-simply-a-beginner-friendly-guide-to-cloud-native-scaling-1d173ce58a61), and [learning journal](https://dev.to/stack-labs/continuous-learning-in-kubernetes-my-voyage-of-discovery-3mbb) offer guided introductions to this path.

Kubernetes is a control system for reconciling declared desired state with observed cluster state. A manifest is a request to the API, not a script that runs once from top to bottom. Controllers repeatedly compare what exists with what should exist and take steps toward convergence.

## The control plane

![Kubernetes control plane and worker node architecture](../../images/diagram-k8s-architecture-control-plane.svg)

The API server authenticates and validates requests, then persists objects in etcd. The scheduler selects a node for unscheduled Pods. Controllers watch API objects and create or update related resources. Kubelets on worker nodes receive assigned Pods and ask the container runtime to run them.

This separation explains many debugging symptoms. An accepted Deployment can exist while no Pod is ready; scheduling, image pulls, volume attachment, or application startup may still fail. Inspect status and events at each layer instead of assuming `kubectl apply` means the workload is running.

## Desired state and reconciliation

Most resources describe desired state: replica count, image, ports, policy, or storage. A controller observes the object and its dependencies, then updates child resources. Reconciliation is asynchronous and may retry after conflicts or temporary failures.

Labels and selectors connect resources. A Deployment manages a ReplicaSet, which manages Pods; a Service selects Pods by labels. A mismatched selector can leave a Service with no endpoints even though both objects appear healthy individually.

## Namespaces are organizational boundaries

Namespaces scope names and support policy, quotas, and ownership. They are not a complete security boundary by themselves. Combine them with RBAC, network policy, Pod security controls, and resource quotas according to the trust model.

Start with a small set of explicit manifests and inspect the resulting objects with `kubectl get`, `describe`, and `events`. Understanding the API relationships is more transferable than memorizing a large catalog of commands.
