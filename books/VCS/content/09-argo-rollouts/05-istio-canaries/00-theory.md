---
title: Theory
---

# Theory: Traffic Split is a Mesh API, Not a Replica Count

In standard Kubernetes networking, a `Service` acts as an L4 load balancer: `kube-proxy` (via `iptables`, `IPVS`, or eBPF) distributes new connections uniformly across every `Ready` pod in the `EndpointSlice`. Because every `Ready` pod receives an equal share of traffic, replica-based canaries cannot separate **exposure** (how much traffic hits the new version) from **capacity** (how many pods exist).

If a service runs `3` stable pods and you want a `5%` canary, you cannot create `0.15` pods. Creating `1` canary pod gives it `1 / 4 = 25%` of traffic—five times the intended blast radius. Conversely, running `100` stable pods just to make `1` canary pod equal `1%` wastes cluster compute.

## Decoupling Exposure from Capacity

A service mesh (such as Istio with Envoy sidecars or Ambient waypoint proxies) moves routing decisions from L4 endpoint selection to L7 proxy configuration.

```text
Client Pod (Envoy) ──► VirtualService (95% stable / 5% canary)
                           ├──► stable Service (3 pods)
                           └──► canary Service (1 pod)
```

With L7 traffic routing enabled:

1. **Pod count satisfies capacity and availability**, not percentage math. A `1%` canary needs only `1` pod (or `2` for zone redundancy), regardless of whether `stable` has `3` or `300` pods.
2. **Traffic weight is an API field**, mutated in milliseconds on the mesh control plane (`VirtualService` or `DestinationRule`) without waiting for pod scheduling, image pulls, or readiness probes during weight increments.
3. **Zero-percent dark launches are possible**. You can deploy `1` canary pod at `setWeight: 0`, verify its health endpoints or mirror traffic to it, and only then shift `1%` of live requests.

## How Argo Rollouts Drives Istio

Argo Rollouts does not implement a data plane. Instead, its controller acts as an Istio control-plane client:

1. On a new revision, the controller scales up the canary `ReplicaSet` (using `setCanaryScale` if specified, or a small default replica count matching `setWeight` / `1` pod minimum) and waits for pods to become `Ready`.
2. Once pods are `Ready`, the controller patches the referenced Istio `VirtualService` (and `DestinationRule`, when using subsets) so the `canary` route weight equals the current `setWeight` and the `stable` route weight equals `100 - setWeight`.
3. `istiod` translates the updated `VirtualService` into Envoy xDS (`RouteConfiguration` / `ClusterLoadAssignment`) and pushes it to every client sidecar or gateway proxy in the mesh.

> [!IMPORTANT]
> Argo Rollouts expects the `VirtualService` to already exist and contain the named `http` (or `tls`/`tcp`) route with both the `stable` and `canary` destinations. The controller mutates the `weight` fields in place; it does not create the `VirtualService` from scratch.

## L7 Mechanics and Connection Reuse

Shifting a `VirtualService` weight from `0` to `10` updates Envoy's cluster weights for **new requests** (HTTP/1.1, HTTP/2, gRPC) at the L7 proxy layer, which is a major advantage over L4 `kube-proxy` where long-lived HTTP/2 or gRPC TCP connections stay pinned to old endpoints.

However, two cases still require care:

- **TCP-level routes (`tls` / `tcp` in `VirtualService`)**: Because Envoy cannot inspect individual L7 requests inside opaque TLS passthrough or raw TCP streams, existing connections remain pinned to whichever backend (`stable` or `canary`) accepted the TCP handshake until the client closes the connection.
- **Unmeshed clients**: A caller running in a namespace without sidecar injection (or hitting a `Service` directly from outside the mesh without traversing an Istio `IngressGateway`) bypasses Envoy completely and falls back to `kube-proxy` L4 load balancing across whatever pods match the `Service` selector.

## Architectural Boundary

Keep the `Rollout` controller's responsibility strictly scoped to **weighting** between two targets. Path prefixes, header rewrites, timeouts, retries, and TLS termination belong in the `VirtualService` and `Gateway` manifests owned by the application or platform team. When the `Rollout` controller patches `VirtualService`, it preserves all other match rules, headers, and filters, updating only the `weight` integers on the configured route.
