---
title: '07. Cilium eBPF CNI Internals and Kubernetes Gateway API'
---

# Cilium eBPF CNI Internals and Kubernetes Gateway API

At scale, legacy `kube-proxy` `iptables` chains degrade into $O(N)$ linear rule traversals on every new connection, turning 10,000 Kubernetes Services into tens of thousands of sequential rules. **Cilium** replaces `iptables` with **eBPF hash maps (`sockops`, `cgroup/connect`, `tc`/XDP) and Maglev consistent hashing** for $O(1)$ service translation, while **Kubernetes Gateway API** replaces fragmented Ingress annotations with typed, role-separated `GatewayClass`, `Gateway`, `HTTPRoute`, and `GRPCRoute` resources.

![Cilium ClusterMesh and Hubble eBPF Observability](../../images/diagram-cilium-clustermesh-hubble.svg)

## Learning goals

By the end of this chapter you can:

- Explain why `kube-proxy` `iptables` scales poorly and how Cilium intercepts `connect()`/`sendmsg()` at the socket layer
- Contrast socket-level LB, eBPF `tc`/XDP node-port LB (with DSR and Maglev), and identity-based L3/L4/L7 security enforcement
- Separate infrastructure vs. application ownership using `GatewayClass`, `Gateway`, and `HTTPRoute`
- Inspect live eBPF service maps, endpoint identities, and dropped flows using `cilium` and `hubble`

## How Cilium Bypasses `kube-proxy`

Cilium attaches eBPF programs to two distinct kernel hook layers depending on whether traffic originates locally on the node or arrives from outside:

1. **Socket-level Load Balancing (`cgroup/connect4`, `cgroup/sendmsg4`):**
   - When a pod calls `connect()` to a `ClusterIP` (`10.96.0.10:80`), Cilium's cgroup eBPF hook rewrites the destination directly to a healthy backend pod IP (`10.244.2.19:8080`) **before a packet is ever constructed**.
   - Every subsequent `send()`/`recv()` on that socket talks directly to the backend pod with zero per-packet `iptables` NAT or extra `conntrack` entries on the host.
2. **North-South NodePort / LoadBalancer (`tc` / XDP + Maglev):**
   - Traffic arriving at a worker node's physical NIC hits Cilium's `tc` (or XDP) ingress hook, looks up the service VIP in an eBPF **Maglev consistent-hashing table**, and forwards it to a backend node—optionally using **Direct Server Return (DSR)** so return traffic exits directly to the client without traversing the ingress node again.
3. **Identity-Based Security Policies (`CiliumNetworkPolicy`):**
   - Instead of rewriting thousands of IP-based `iptables` rules every time pods autoscale, Cilium maps each pod's Kubernetes label set to a numeric **security identity** (e.g., `id=4182` for `app=checkout,env=prod`).
   - Packets carry that identity in the VXLAN/Geneve header (or IPsec metadata) across nodes; eBPF policy maps enforce allow/deny in $O(1)$ hash lookups.

| Feature | Legacy `kube-proxy` (`iptables`) | Cilium eBPF (`kube-proxy-free`) |
|---|---|---|
| **Service lookup complexity** | $O(N)$ sequential chain rules | $O(1)$ eBPF hash / Maglev table lookup |
| **ClusterIP translation point** | Per-packet Netfilter PREROUTING/OUTPUT | Socket `connect()`/`sendmsg()` time (zero per-packet NAT) |
| **Policy granularity** | L3/L4 IP-based (via separate CNI) | Identity-based L3/L4 + Envoy-backed L7 (HTTP path/method, gRPC, DNS) |
| **Observability** | Logs/tcpdump per netns | Kernel ring-buffer events streamed by **Hubble** (per-pod DNS, HTTP, drop reasons) |

## Kubernetes Gateway API Architecture

Legacy `Ingress` crammed TLS, timeouts, canary weights, and CORS into vendor-specific annotations on a single resource. **Gateway API** splits responsibilities across three persona-aligned objects:

```text
Cluster Operator      ──► GatewayClass  (controller: cilium)
Platform / NetOps     ──► Gateway       (listeners: :443 TLS, cert refs, allowed namespaces)
Application Teams     ──► HTTPRoute / GRPCRoute / TLSRoute (paths, headers, canary weights)
```

### Canary Split with `HTTPRoute`

```yaml
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata:
  name: api-canary
  namespace: prod
spec:
  parentRefs:
    - name: prod-gateway
      sectionName: https
  hostnames:
    - api.example.internal
  rules:
    - matches:
        - path:
            type: PathPrefix
            value: /v1
          headers:
            - name: x-canary-optin
              value: "true"
      backendRefs:
        - name: api-canary
          port: 8080
    - matches:
        - path:
            type: PathPrefix
            value: /v1
      backendRefs:
        - name: api-stable
          port: 8080
          weight: 90
        - name: api-canary
          port: 8080
          weight: 10
```

## L7 Policy and DNS-Aware Egress (`CiliumNetworkPolicy`)

Cilium can also enforce DNS-FQDN egress rules (`toFQDNs`) by inspecting DNS responses in eBPF/Hubble and dynamically populating allowed destination IPs:

```yaml
apiVersion: cilium.io/v2
kind: CiliumNetworkPolicy
metadata:
  name: checkout-egress-allowlist
  namespace: prod
spec:
  endpointSelector:
    matchLabels:
      app: checkout
  egress:
    - toEndpoints:
        - matchLabels:
            k8s:io.kubernetes.pod.namespace: kube-system
            k8s-app: kube-dns
      toPorts:
        - ports: [{ port: "53", protocol: UDP }]
          rules:
            dns:
              - matchPattern: "*.stripe.com"
    - toFQDNs:
        - matchPattern: "*.stripe.com"
      toPorts:
        - ports: [{ port: "443", protocol: TCP }]
```

> [!WARNING]
> **DNS TTL and IP churn trap:** For `toFQDNs` policies to work reliably, pods **must** query the cluster DNS server that Cilium's DNS proxy intercepts (usually `kube-dns` / CoreDNS), and you should avoid mixing hardcoded external DoH resolvers inside application pods, which bypasses `toFQDNs` learning.

## Live Verification with `cilium` and `hubble`

```bash
# 1. Confirm kube-proxy replacement and Gateway API controller status
cilium status --wait

# 2. Inspect kernel eBPF service load-balancer map (ClusterIP -> backend pods)
kubectl -n kube-system exec ds/cilium -- cilium-dbg bpf lb list

# 3. Inspect security identities and endpoint policy enforcement state
kubectl -n kube-system exec ds/cilium -- cilium-dbg endpoint list

# 4. Stream dropped packets and DNS/HTTP verdicts in real time with Hubble
hubble observe --namespace prod --verdict DROPPED -f
hubble observe --pod prod/checkout --protocol http --last 20
```

## Related reading

- [Kubernetes Services, kube-proxy, and Cilium eBPF](03-kubernetes-services-and-dataplanes.md)
- [Ingress, Gateway API, and NetworkPolicy](04-ingress-gateway-api-and-network-policy.md)
- [Kubernetes BGP, Egress Gateways and Multi-Cluster Networking](05-kubernetes-bgp-egress-and-multicluster.md)
- [eBPF, XDP, and TC Dataplane](../07-d-dataplanes-and-traffic-delivery/01-ebpf-xdp-and-tc-dataplane.md)
