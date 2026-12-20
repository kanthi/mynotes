# Services, DNS, and the CNI

The [Kubernetes networking explainer](https://medium.com/write-a-catalyst/kubernetes-networking-explained-2beea9462fc5) compares Pod addressing and the ClusterIP, NodePort, and LoadBalancer Service types.

## Evaluate eBPF and direct-LAN Pod networking by their trade-offs

An eBPF-based CNI can implement routing, service handling, policy, and visibility in a different dataplane than iptables. Before adopting one, verify the kernel requirements, supported features, upgrade path, and the commands the on-call team will use to inspect dropped traffic. The change is valuable when it solves a measured networking or observability need, not simply because the implementation is newer.

Attaching a Pod through macvlan can give it an address on the physical LAN, which may help with legacy service discovery but changes the network's address-management and security model. Reserve addresses, decide how the host reaches those interfaces, and confirm that the switch permits the extra MAC addresses. The [Cilium and eBPF networking discussion](https://freedium-mirror.cfd/medium.com/@DynamoDevOps/why-teams-should-start-thinking-seriously-about-cilium-and-ebpf-in-kubernetes-networking-ae74197251af) and [K3s with Podman macvlan example](https://github.com/josephaw1022/k3s-podman-macvlan) illustrate these options.

## Debug the packet path by hop

![Kubernetes service discovery and packet path](../../images/diagram-k8s-service-dns-packet-path.svg)

For Pod-to-Pod traffic, check that both Pods are ready, their addresses and routes are correct, and the CNI has programmed the node interfaces. For Pod-to-Service traffic, verify the Service selector and EndpointSlices before investigating kube-proxy or an eBPF replacement. For ingress traffic, follow the path from external load balancer through Gateway or Ingress, Service, and destination Pod. NetworkPolicy can block a path even when names and endpoints are correct, so test from the actual source namespace and identity.

The [Kubernetes networking deep dive](https://freedium-mirror.cfd/medium.com/cloud-wizards/kubernetes-networking-a-deep-dive-6f87b1531d90) and [networking overview](https://medium.com/write-a-catalyst/kubernetes-networking-explained) provide additional diagrams and examples.

## Trace a Service DNS failure

Cluster DNS usually resolves a Service name to its virtual address, while a headless Service can return endpoint addresses directly. Check the name, namespace, Service selector, and EndpointSlice before changing CoreDNS. From a Pod, inspect its resolver configuration and run a query for the fully qualified service name; from the cluster, check the DNS Service and CoreDNS logs. This separates a naming problem from a missing endpoint, blocked network path, or broken resolver.

The [CoreDNS resolution walkthrough](https://freedium-mirror.cfd/medium.com/devops-ai-decoded/inside-kubernetes-dns-how-coredns-resolves-service-names-like-magic-50d6a018844b) follows a request from Pod resolver to Service records.

The Kubernetes network model expects each Pod to have an address and allows Pods to communicate according to cluster policy. A CNI plugin implements the node and Pod dataplane; it may also provide network policy, encryption, or service routing.

## Service discovery

A Service selects Pods and gives clients a stable virtual endpoint. CoreDNS resolves service names using cluster DNS records. If DNS fails, check the Pod's resolver configuration, the CoreDNS Pods and logs, and whether the requested Service exists in the namespace the client expects.

Service ports, target ports, selectors, and endpoints must agree. Use EndpointSlices to see which backends are currently selected. For NodePort or LoadBalancer Services, the path also depends on node firewall rules or an external load-balancer implementation.

## Understand the installed dataplane

Some clusters use kube-proxy with nftables or iptables rules; others use eBPF-based service handling such as Cilium. Do not assume both paths are active. Confirm the distribution's configuration and inspect the tool that owns packet forwarding. Changing CNI components without accounting for the existing service implementation can break connectivity.

NetworkPolicy resources have no effect unless the installed CNI enforces them. Write policies with both ingress and egress requirements in mind, and test DNS, health checks, and required service calls after applying a default-deny rule.

Debug from the outside inward: client DNS, ingress or load balancer, Service endpoints, node routing, policy, and Pod listener. A packet capture or CNI flow tool can confirm where the packet disappears.

## Treat the CNI as part of the cluster's security boundary

The CNI determines pod addressing, routing, and often network policy enforcement. Cilium adds eBPF-based datapath and observability options; that can improve visibility across services, but it also makes kernel compatibility, upgrade order, and policy testing part of cluster operations. Adopt it to solve a concrete networking or visibility need, and validate policy behavior with representative traffic before relying on it for isolation. The [Cilium and eBPF overview](https://medium.com/@DynamoDevOps/why-teams-should-start-thinking-seriously-about-cilium-and-ebpf-in-kubernetes-networking-ae741972) frames the adoption case.

For lab routing beyond ordinary pod networking, containerlab and FRRouting can reproduce a routed MPLS L3VPN topology. This is a way to make routing behavior testable alongside Kubernetes, but the network emulation is a separate layer from the cluster CNI; document which component owns each route and address. See the [containerlab and FRRouting lab](https://note.com/ya04su/n/n4ecf98ee7523?sub_rt=share_pb) and the [K3s Podman/macvlan example](https://github.com/josephaw1022/k3s-podman-macvlan).
