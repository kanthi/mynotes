# Workloads and rollout behavior

Rolling updates work only when old and new Pods can safely coexist. Tune `maxSurge` and `maxUnavailable` for capacity, gate readiness on the ability to serve real traffic, and keep database changes backward-compatible during the overlap. Record the old image digest and use rollout history as one recovery aid, while remembering that `rollout undo` cannot reverse data migrations or external side effects. The [rolling update and rollback guide](https://medium.com/write-a-catalyst/kubernetes-deployments-rolling-updates-rollbacks-zero-downtime-deployments-complete-guide-1eee3cc18230) and [Deployment/ReplicaSet/Service walkthrough](https://medium.com/@tushar.jadhav29/kubernetes-deep-dive-deployments-replicasets-services-with-diagrams-real-examples-80edbd9229df) provide more examples.

## Keep Pod templates reviewable

A Pod template is part of the workload API: labels connect it to Services, the security context defines its authority, and probes plus resource requests influence when it receives traffic and where it can be scheduled. I keep the template explicit and validate the rendered YAML before applying it. A ReplicaSet will recreate a Pod, but it cannot make an unhealthy configuration healthy; inspect readiness, events, and the container's actual command before increasing replica counts.

The [Pods with YAML walkthrough](https://freedium-mirror.cfd/blog.stackademic.com/kubernetes-pods-with-yaml-complete-beginner-to-pro-guide-step-by-step-guide-with-visuals-0571b32215a3) and [Deployment, ReplicaSet, and Service deep dive](https://medium.com/write-a-catalyst/kubernetes-deployments-replicasets-services-deep-dive) are guided exercises for these relationships.

## Keep a deployable example small and complete

A useful microservices learning project should include the application, Services, probes, resource settings, configuration, and a repeatable deployment command. A voting or interview-demo application can teach how these pieces connect, but it should not be treated as a production architecture just because it has several services. I keep the example small enough to rebuild, then add ingress, persistent state, and policy only when the experiment needs them.

During a rollout, compare the rendered manifests, watch readiness and events, and keep rollback steps available. A Deployment's rolling strategy cannot protect an incompatible schema or a migration with irreversible side effects. The [deployment-template case study](https://pyaephyoeshein.medium.com/how-i-built-a-kubernetes-deployment-template-for-my-devops-interview-7fb16bb58ce7) is an example for practice rather than a production blueprint.

Choose a workload controller based on the identity and lifecycle the application needs. Deployments suit interchangeable stateless replicas. StatefulSets provide stable identities and ordered operations for workloads that need them. DaemonSets place one Pod per eligible node, while Jobs and CronJobs represent finite work.

## Declare health and resources

Readiness probes determine whether a Pod should receive traffic. Liveness probes can restart a process that is stuck, while startup probes allow slow initialization without premature liveness failures. A probe should test the application's ability to serve, not merely whether its process exists.

Set CPU and memory requests based on measured use. Requests affect scheduling; limits constrain runtime use. Poorly chosen CPU limits can throttle latency-sensitive services, while missing memory limits can let one Pod pressure the node. Start with observed behavior and revisit after load tests.

## Roll out safely

A Deployment rollout creates a new ReplicaSet and gradually replaces old Pods. Configure `maxUnavailable` and `maxSurge` for the service's capacity and availability needs. Use readiness checks so traffic shifts only after a new instance is ready.

Before changing an image, inspect the rollout strategy and application compatibility. Database schema changes may need an expand-and-contract sequence so old and new versions can coexist. `kubectl rollout status` reports progress, and `kubectl rollout undo` can restore a prior ReplicaSet when the change is reversible.

## Treat manifests as interfaces

Keep configuration in version control, validate it before applying, and separate environment-specific values from the workload definition. Avoid copying a large manifest and changing it by hand for every environment; a small templating or package layer is easier to audit.
