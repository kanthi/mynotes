# Networking, Compose, and daemon security

## Understand where Podman and Kubernetes fit

Docker and Podman build and run containers on one host; Kubernetes schedules workloads across a cluster through a control plane. Podman can generate or consume Kubernetes-style manifests for local workflows, but that does not reproduce the full Kubernetes API, scheduling, storage, or policy behavior. I use a local container runtime for image iteration and test the manifest against the target cluster before treating it as deployable.

The [Docker, Podman, and Kubernetes comparison](https://freedium-mirror.cfd/mvineetsharma.medium.com/docker-podman-and-kubernetes-from-containers-to-cloud-native-reality-16ed6be3b9ca) explains the different roles, while the [Podman-in-production walkthrough](https://freedium-mirror.cfd/mvineetsharma.medium.com/podman-kubernetes-in-production-2262bed3cb6b) is a case study to compare with the actual cluster runtime.

Containers need a network path for service discovery, egress, and ingress. Docker and Podman offer different runtime models, but both require explicit port publishing and network policy.

## Separate internal and external paths

Services on a private container network can use service names without publishing every port on the host. Publish only the proxy or endpoint that must receive external traffic. Document which address a published port binds to; `0.0.0.0` exposes it on all host interfaces.

Compose can describe a small multi-container application, including dependencies, networks, volumes, and health checks. Dependency ordering does not guarantee application readiness; use health checks and retry behavior in the service itself. Keep persistent data outside the disposable container layer.

## Protect runtime control

Access to the Docker socket is effectively host-level access. Do not mount it into an application or coding-agent container merely to make nested builds convenient. Rootless Podman can reduce some host privilege risks, but configuration and kernel capabilities still matter.

Use dedicated networks, drop unnecessary capabilities, set resource limits, and avoid privileged mode. Store secrets in a runtime secret mechanism or mounted file with restricted permissions. For untrusted workloads, consider a VM boundary because containers share the host kernel.

Docker Swarm can schedule replicated services across a small cluster, but Kubernetes or a managed platform may be more appropriate as requirements grow. Choose based on service discovery, update, recovery, and team operating skills rather than feature count.
