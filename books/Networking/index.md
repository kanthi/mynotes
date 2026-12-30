---
unnumbered: true
---

# Networking

Learn networking from first principles to NetOps by designing, building, breaking, and verifying networks. Containerlab and netlab support labs using freely available images, including FRR, Arista cEOS, and Nokia SR Linux.

![Distribution switch with multi-homed servers](images/diagram-dist-switch-multihome.svg)

## Read from the wire to a signed-in application

| Topic | Reading path | Question to answer |
|---|---|---|
| Foundations | [Nodes and interfaces](content/02-networking-foundations/01-what-is-networking.md) → [layered models and protocol contracts](content/02-networking-foundations/02-tcpip-and-layered-models.md) | Which device makes each forwarding decision, and what fields does it need? |
| Physical links and LANs | [Signals and NICs](content/02-networking-foundations/14-from-signals-to-frames.md) → [Ethernet switching](content/03-layer-2/01-ethernet-mac.md) → [VLANs and trunks](content/03-layer-2/02-vlans-trunks.md) | Where does a bit become a frame, and how far can a broadcast travel? |
| Addressing, routing, and conversations | [A packet across a router](content/02-networking-foundations/03-packets-frames-encapsulation.md) → [subnetting](content/02-networking-foundations/05-ipv4-addressing-and-subnetting.md) → [a connection across the Internet](content/04-ip-routing-services/10-follow-a-connection-across-the-internet.md) → [fragmentation and ICMP](content/04-ip-routing-services/04-icmp-path-mtu.md) → [TCP and UDP](content/02-networking-foundations/09-transport-tcp-udp.md) | Which addresses change at a hop, and which endpoint recovers missing data? |
| Applications and virtual networks | [Host configuration and DNS](content/02-networking-foundations/10-common-application-protocols.md) → [URLs and HTTP](content/02-networking-foundations/15-from-a-url-to-a-web-response.md) → [peer discovery and verified delivery](content/02-networking-foundations/16-peer-discovery-and-piece-verification.md) → [virtual interfaces, overlays, and SDN](content/07-a-overlays-tunnels/11-virtual-interfaces-and-sdn.md) | Who resolves a name, who serves a resource, and who installs the path? |
| Security and privacy | [Keys and encryption boundaries](content/06-policy-qos-hardening/12-keys-identities-and-encryption-boundaries.md) → [firewall decisions](content/06-policy-qos-hardening/07-nftables-fundamentals.md) → [federated identity and access](content/06-policy-qos-hardening/13-federated-login-and-api-authorization.md) → [onion routing](content/07-a-overlays-tunnels/12-onion-routing-and-observer-visibility.md) | Who can read the request, authenticate the user, or authorize the operation? |

## 10-Volume Learning Path

1. **Volume I — Lab Platform & Foundations:** [Lab platform](content/01-lab-platform/index.md) on macOS/Linux (Containerlab, netlab, c9s) and [networking foundations](content/02-networking-foundations/index.md) from physical signals and addressing to end-to-end packet journeys.
2. **Volume II — Layer 2, IP Routing & Core Services:** [Layer 2, wireless, and IoT mesh](content/03-layer-2/index.md), [IP routing and Path MTU](content/04-ip-routing-services/index.md), and [network services](content/04-network-services/index.md) (FHRP, DHCP/Option 82, DNS architecture & security, NTP/PTP, and IPv6 transition).
3. **Volume III — Dynamic Routing, Overlays & Fabrics:** [Dynamic routing](content/05-dynamic-routing/index.md) (OSPF, IS-IS, BGP, BFD, RPKI, SRv6), [overlays and tunnels](content/07-a-overlays-tunnels/index.md) (WireGuard, IPsec, VXLAN, EVPN), and [fabrics and multi-area design](content/07-b-fabrics-multi-area/index.md).
4. **Volume IV — Transport, TLS & Application Delivery:** [Transport internals](content/08-transport-and-applications/index.md) (TCP, UDP, QUIC), [TLS, PKI, and cryptographic protocols](content/08-tls-pki/index.md), and [HTTP, proxies, and traffic delivery](content/08-http-proxies/index.md).
5. **Volume V — Cloud, Kubernetes & Programmable Dataplanes:** [Cloud and Kubernetes networking](content/07-c-cloud-kubernetes-networking/index.md) and [programmable dataplanes](content/07-d-dataplanes-and-traffic-delivery/index.md) (eBPF, XDP, Cilium).
6. **Volume VI — Network Security, BGP Security & Forensics:** [Policy, QoS, and hardening](content/06-policy-qos-hardening/index.md), [BGP security](content/08-bgp-security/index.md) (hijacks, route leaks, RPKI ROV, IRR, ASPA), and [network forensics](content/08-network-forensics/index.md).
7. **Volume VII — NetOps & Network Automation:** [Security operations and NetOps](content/06-security-operations/index.md) (IPFIX, BMP, gNMI, Batfish, Suzieq) and [network automation with Ansible](content/11-network-automation-with-ansible/index.md) (core mechanics, connection plugins, multi-vendor resource modules, Jinja2, Source of Truth, CI/CD, and AWX/AAP).
8. **Volume VIII — Hands-On Lab Workbook & Capstones:** [Lab workbook](content/09-lab-workbook/index.md) (grouped across Foundations/L2, Routing/BGP, Services/Security/IPv6, Overlays/EVPN/Telemetry, and Failure Drills), plus [capstone projects C1–C4](content/09-projects/index.md).
9. **Volume IX — Command Reference:** [Command reference](content/10-command-reference/index.md) side-by-side NOS translation matrix and cheat sheets for FRR, Arista EOS/cEOS/vEOS, Nokia SR Linux, Containerlab/netlab/Linux, and Cisco/Junos.
10. **Volume X — Cisco — CCNA 200-301 v2.0 with Packet Tracer:** Complete 49-lesson [CCNA 200-301 v2.0 course](content/13-cisco-ccna-v2/index.md) built around the NetCo enterprise lab across all five exam domains (infrastructure, switching, IP routing & FHRP, services & security, AI & automation, plus integrated scenarios and a 40-question mock exam), paired with [Cisco Packet Tracer labs & resources](content/12-cisco-packet-tracer/index.md) (10 core labs, free `.pka`/`.pkt` sources, and 14-topic checklist).

Use the [workbook guide and learning paths](content/09-lab-workbook/00-workbook-guide.md) to choose exercises and prerequisites. Use each diagram to predict the path, build the lab, verify the control and data planes, then introduce a failure and explain what changed. The workbook includes optional cEOS exercises that require an independently obtained image; consult the image provider for access and licensing. The workbook complements the core chapters: choose labs that match your topic and available images.

Every serious lab should include a topology and addressing plan, verification, and a failure scenario. Topology diagrams follow the shared illustrated light and dark SVG standard; conceptual diagrams explain the behavior being tested.
