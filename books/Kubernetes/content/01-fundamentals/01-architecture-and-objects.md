# Architecture and the object model

A Deployment reports three available replicas. Its Service has no matching backends. Which object would you inspect first? Follow the controllers that keep Pods running, then check how the Service selects traffic destinations.

## Learn the control loop before the product catalog

I find the Kubernetes API easier to understand when I follow one workload from declaration to running process: a client submits an object, the API server validates and stores it, controllers notice the difference between desired and current state, the scheduler selects a node, and the kubelet asks the container runtime to start the Pod. Services, ConfigMaps, PVCs, and policy objects add behavior around that basic loop.

A useful practice sequence is to write a Pod, wrap it in a Deployment, expose it with a Service, add probes and resource requests, then observe a rollout and intentionally debug a failure. Only after that do I add ingress, persistent state, GitOps, and operators. The [Kubernetes basics crash course](https://freedium-mirror.cfd/aws.plainenglish.io/kubernetes-basics-crash-course-428c6092670c), [Kubernetes from scratch](https://freedium-mirror.cfd/medium.com/write-a-catalyst/kubernetes-from-scratch-8c936210904d), [architecture guide](https://freedium-mirror.cfd/medium.com/write-a-catalyst/kubernetes-architecture-clear-and-easy-to-memorize-571ac2c4310b), [beginner-friendly scaling guide](https://freedium-mirror.cfd/blog.devops.dev/kubernetes-explained-simply-a-beginner-friendly-guide-to-cloud-native-scaling-1d173ce58a61), and [learning journal](https://dev.to/stack-labs/continuous-learning-in-kubernetes-my-voyage-of-discovery-3mbb) offer guided introductions to this path.

Kubernetes is a control system for reconciling declared desired state with observed cluster state. A manifest is a request to the API, not a script that runs once from top to bottom. Controllers repeatedly compare what exists with what should exist and take steps toward convergence.

## The control plane

![Kubernetes control plane and worker node architecture](../../images/diagram-k8s-architecture-control-plane.svg)

The API server authenticates and validates requests, then persists objects in etcd. The scheduler selects a node for unscheduled Pods. Controllers watch API objects and create or update related resources. Kubelets on worker nodes receive assigned Pods and ask the container runtime to run them.

This separation explains many debugging symptoms. An accepted Deployment can exist while no Pod is ready; scheduling, image pulls, volume attachment, or application startup may still fail. Inspect status and events at each layer instead of assuming `kubectl apply` means the workload is running.

## Separate ownership from selection

A Deployment manages ReplicaSets, and a ReplicaSet manages Pods. A Service with a selector can route to Pods from different controllers. Changing a Service selector can therefore change traffic without triggering a rollout. The [ownership guide](https://kubernetes.io/docs/concepts/overview/working-with-objects/owners-dependents/) and [Service reference](https://kubernetes.io/docs/concepts/services-networking/service/) describe these relationships. The [visual introduction](https://medium.com/@thetechfusionist/most-kubernetes-tutorials-fail-this-one-builds-real-understanding-with-visuals-b3dd649356be) provides a complementary overview.

For a read-only exercise, use a namespace containing a Service called `web`, or substitute an existing name. Keep all observations in the same context and namespace.

```bash
kubectl get deployment,replicaset,pod --show-labels
kubectl get service web -o jsonpath='{.spec.selector}{"\n"}'
kubectl get endpointslice -l kubernetes.io/service-name=web -o yaml
```

Suppose the selector requires `app=web,tier=frontend`, but the Pods carry `app=web,tier=ui`. Both entries must match. Adding replicas with the same labels leaves the mismatch in place. If the labels match, compare the endpoint addresses with Pod IPs and inspect the readiness conditions. A listed endpoint can still be unready. If a Service has no selector, first establish who manages its EndpointSlices.

## Desired state and reconciliation

Most resources describe desired state: replica count, image, ports, policy, or storage. A controller observes the object and its dependencies, then updates child resources. Reconciliation is asynchronous and may retry after conflicts or temporary failures.

Labels and selectors connect resources. A Deployment manages a ReplicaSet, which manages Pods; a Service selects Pods by labels. A mismatched selector can leave a Service with no endpoints even though both objects appear healthy individually.

## Namespaces are organizational boundaries

Namespaces scope names and support policy, quotas, and ownership. They are not a complete security boundary by themselves. Combine them with RBAC, network policy, Pod security controls, and resource quotas according to the trust model.

Start with a small set of explicit manifests and inspect the resulting objects with `kubectl get`, `describe`, and `events`. Understanding the API relationships is more transferable than memorizing a large catalog of commands.
