---
title: Control, Data, and Management Planes
---

# Control, Data, and Management Planes

Modern network devices—from hardware top-of-rack switches to Linux hosts running FRR or Cilium—separate packet handling into three distinct architectural planes: the **Data Plane**, the **Control Plane**, and the **Management Plane**. Confusing these planes leads to misdiagnosing rate-limited `mtr` hops as packet loss, overloading router CPUs with transit traffic, or losing out-of-band management access during a routing storm.

![Network architecture separating the high-speed Data Plane (forwarding packets via FIB and MAC tables), the Control Plane (computing routes via BGP, OSPF, and ARP/NDP), and the Management Plane (configuration and telemetry via SSH, NETCONF, gNMI, and SNMP)](../../images/diagram-network-planes.svg)

## The Three Planes Defined

| Plane | Responsibility | Execution Path | Latency / Throughput Profile | Representative Protocols & Tools |
| --- | --- | --- | --- | --- |
| **Data Plane** (Forwarding) | Moves packets/frames from ingress to egress using precomputed tables | ASIC / TCAM, NIC hardware offload, XDP / eBPF, Linux kernel fast-path | Sub-microsecond to microseconds; line-rate (10G–800G+) | Ethernet, IP forwarding, NAT, ACLs, VXLAN, WireGuard |
| **Control Plane** | Learns topology, computes paths, resolves neighbours, programs the Data Plane | Router CPU / Linux userspace daemons (`frr`, `bird`, `systemd-networkd`) | Milliseconds to seconds; CPU-bound | BGP, OSPF, IS-IS, STP, LACP, ARP/NDP, ICMP generation |
| **Management Plane** | Configures, monitors, and audits the device | Management VRF / OOB NIC, agent processes | Seconds to minutes; human/API-driven | SSH, NETCONF/RESTCONF, gNMI, OpenTelemetry, Prometheus, SNMP |

### RIB vs. FIB: How Control Programs Data

The separation between Control and Data planes is clearest in routing:

1. **RIB (Routing Information Base)**: Owned by the Control Plane (e.g., FRR `bgpd`/`ospfd` + `zebra`). It holds all learned candidate routes, AS paths, MEDs, local preferences, and administrative distances.
2. **FIB (Forwarding Information Base)**: Owned by the Data Plane (Linux kernel routing table or switch ASIC LPM table). Only the winning best paths from the RIB are installed into the FIB for fast longest-prefix-match lookup.

When BGP flaps or a full Internet table (~950,000+ IPv4 prefixes and ~200,000+ IPv6 prefixes) reconverges, the Control Plane CPU spikes calculating best paths and programming the FIB, while already-installed flows in the Data Plane continue forwarding at line rate.

```bash
# Inspect the Linux kernel FIB (Data Plane table) vs. routing daemon RIB
ip route show table main | head -n 20
ip -s route show cache 2>/dev/null

# If running FRR, inspect Control Plane RIB (requires vtysh)
sudo vtysh -c "show ip bgp summary"
```

## Control-Plane Policing (CoPP) and Punt Paths

Every packet destined *to* the router itself (BGP TCP/179, OSPF IP proto 89, SSH, ICMP Echo, TTL=1 traceroute probes) or requiring exception handling (IP options, unresolved ARP, MTU exceeded) is **punted** from the high-speed Data Plane to the Control Plane CPU.

Without **Control-Plane Policing (CoPP)**, a transit DDoS flood of TTL=1 packets or bogus BGP SYNs can saturate the router CPU, starving BGP keepalives and causing routing adjacencies to drop. Hardware switches and Linux routers apply strict hardware/TC/nftables rate limits on punted traffic.

> [!NOTE]
> Control-plane rate limiting explains why a single hop in `mtr` or `traceroute` can show 50% packet loss while the destination shows 0% loss: the router's ASIC forwards transit data-plane traffic at 100%, while CoPP drops excess ICMP Time Exceeded generation on the CPU. See [ICMP and Path Diagnostics](08-icmp-and-path-diagnostics.md) for details.

## Management Plane Isolation (OOB and Management VRF)

In production networks, management traffic (SSH, gNMI, Prometheus scraping, syslog) should never compete with production data-plane saturation or depend on the default routing table (`main`) remaining healthy:

- **Out-of-Band (OOB) Management**: Dedicated physical management network (`eth0` / `mgmt0`) wired to a separate management switch, isolated from production uplinks.
- **Management VRF on Linux**: Places the management NIC and its default route into an isolated **Virtual Routing and Forwarding (VRF)** device (`mgmt`, table `1000`) so a BGP/OSPF default-route withdrawal in `main` never breaks SSH access.

```bash
# Create a dedicated Linux Management VRF and bind eth0 to it
sudo ip link add mgmt type vrf table 1000
sudo ip link set dev mgmt up
sudo ip link set dev eth0 master mgmt
sudo ip route add default via 192.0.2.1 dev eth0 table 1000

# Run SSH or diagnostic commands inside the management VRF
sudo ip vrf exec mgmt ssh admin@192.0.2.10
```

> [!CAUTION]
> Never bind SSH (`sshd`) solely to `0.0.0.0` in the default VRF on an internet-facing router without strict ACLs, and never place OOB management IPs in the same routing table as production transit without policy rules—otherwise a leaked default route or asymmetric return path will lock operators out during an outage.

## Modern 2025–2026 Management & Telemetry Stack

Legacy polling via **SNMPv2c/v3** is largely superseded in modern infrastructure by streaming, structured telemetry and declarative configuration:

- **gNMI (gRPC Network Management Interface)** + **OpenConfig** YANG models: Replaces CLI screen-scraping and slow SNMP MIB walks with sub-second streaming telemetry over HTTP/2 + TLS.
- **eBPF / XDP observability**: On Linux servers and cloud-native CNI nodes (Cilium), eBPF programs attached at XDP or `tc` inspect data-plane drops (`dropwatch`, `pwru`, Hubble) without copying packets to userspace.
- **Zero-Touch Provisioning (ZTP)** and GitOps: Switches and Linux routers pull declarative configs (Ansible, Nornir, NixOS, or SONiC config DBs) over the management plane rather than relying on manual `conf t` edits.

## Failure Modes Across Planes

| Incident Pattern | Affected Plane | Observable Symptom | Isolation / Mitigation |
| --- | --- | --- | --- |
| BGP peer flaps or full-table reconvergence | Control Plane | High CPU on `bgpd`; existing flows keep passing until FIB updates | Graceful Restart, BFD timers tuned to link stability, prefix limits |
| CoPP drops legitimate routing keepalives | Control Plane | BGP/OSPF adjacency drops under DDoS | Prioritize BGP (`179`) / BFD (`3784`) / OSPF above ICMP/SSH in CoPP |
| TCAM / FIB table exhaustion | Data Plane | Hardware falls back to CPU software forwarding or drops new prefixes | Aggregate prefixes, filter `/25–/32` leaks, monitor FIB utilization |
| Management plane unreachable during transit outage | Management Plane | SSH/telemetry times out when production BGP withdraws default | Isolate OOB NIC in a dedicated `mgmt` VRF |

See [Host Forwarding and Routing Intro](11-host-forwarding-and-routing-intro.md) for how the Linux kernel evaluates FIB tables and policy rules.
