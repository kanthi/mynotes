---
title: 'Private VLANs, Port Isolation and Q-in-Q: Separating Tenants at Layer 2'
---

# Private VLANs, Port Isolation and Q-in-Q: Separating Tenants at Layer 2

Standard 802.1Q VLANs hit two structural walls at scale: dedicating one VLAN and IP subnet per tenant wastes IPv4 address space and caps a switch at 4,094 VLANs, while placing multiple tenants in one shared VLAN exposes them to lateral Layer 2 attacks (ARP spoofing, DHCP spoofing, east-west sniffing). Port isolation, Private VLANs (PVLANs), and IEEE 802.1ad Q-in-Q solve different parts of this problem.

## Choosing the Right Layer 2 Isolation Primitive

| Mechanism | Scope | Tagging | Primary Use Case |
| :--- | :--- | :--- | :--- |
| **Port Isolation (Protected Ports)** | Single switch only | None (local ASIC ACL/mask) | Simple hotel/campus Wi-Fi APs or edge switches blocking peer-to-peer traffic |
| **Private VLANs (RFC 5517)** | Multi-switch L2 domain | Primary + Secondary VLAN IDs | Shared-subnet multi-tenancy (hosting, DMZs, IXPs) |
| **802.1ad Q-in-Q** | Metro / Carrier / DC interconnect | Outer S-Tag (`0x88a8`) + Inner C-Tag (`0x8100`) | Tunneling customer VLANs transparently across a provider core; >4094 services |

## Port Isolation (Protected Ports)

Port isolation enforces a single local rule inside one switch: **isolated (protected) ports cannot forward frames to other isolated ports**, even though they share the same VLAN and IP subnet. They can only communicate with unprotected (uplink) ports.

On Linux bridges, port isolation is built directly into the kernel via `isolated on`:

```bash
# Isolate two tenant ports on br0 so they can reach eth0 (uplink) but not each other
bridge link set dev veth-tenant1 isolated on
bridge link set dev veth-tenant2 isolated on
bridge link set dev eth0 isolated off

# Verify isolated flag
bridge -d link show dev veth-tenant1 | grep isolated
```

> [!WARNING]
> Port isolation is strictly **local to one switch**. If an isolated frame travels up an un-isolated trunk to a second switch, the second switch does not know the source port was isolated and can hairpin the frame back down unless you use Private VLANs across the trunk.

## Private VLANs (RFC 5517)

Private VLANs extend port isolation across multiple switches by splitting one **Primary VLAN** into one or more **Secondary VLANs** with distinct forwarding rules:

- **Promiscuous Port (`P`)**: Connects to the default gateway, firewall, or shared services. Communicates with **all** ports (promiscuous, isolated, and community) in the PVLAN.
- **Isolated Secondary VLAN (`I`)**: Ports in an isolated VLAN can communicate **only** with Promiscuous ports—never with each other or with Community ports, even across switch trunks.
- **Community Secondary VLAN (`C`)**: Ports within the same Community VLAN can communicate with each other and with Promiscuous ports, but not with Isolated ports or other Communities.

### The Gateway / Proxy-ARP Requirement

If two isolated hosts (`192.0.2.10/24` and `192.0.2.11/24`) ever need to reach each other via a firewall attached to the Promiscuous port, they will normally try to ARP directly for each other because they share `/24`—which the PVLAN blocks. Enabling **`local-proxy-arp`** on the gateway SVI causes the router to answer ARP requests on behalf of other hosts in the same subnet, forcing inter-tenant traffic up through the firewall where L3 policy is enforced.

## IEEE 802.1ad Q-in-Q (Provider Bridging)

When a service provider or multi-tenant fabric must carry customers' own 802.1Q VLANs without renumbering or colliding with other customers' VLAN IDs, **802.1ad (Q-in-Q)** prepends a second outer Service Tag (**S-VLAN**, TPID `0x88a8`) in front of the customer's Customer Tag (**C-VLAN**, TPID `0x8100`):

```text
+----------+----------+----------------+----------------+-----------+---------+
| Dst MAC  | Src MAC  | S-Tag (0x88a8) | C-Tag (0x8100) | EtherType | Payload |
+----------+----------+----------------+----------------+-----------+---------+
```

- **4,094 x 4,094 Capacity**: Over 16 million customer-VLAN combinations across the carrier core.
- **Core Transparency**: Provider core switches learn MACs and forward based solely on the outer `S-VLAN`, leaving all customer `C-VLAN` tags untouched.

### Hands-On Linux Q-in-Q Example

```bash
#!/usr/bin/env bash
set -euo pipefail

# Stack an inner 802.1Q C-VLAN (vid 100) inside an outer 802.1ad S-VLAN (vid 500) on dummy0
ip link add dummy0 type dummy && ip link set dummy0 up
ip link add link dummy0 name dummy0.500 type vlan proto 802.1ad id 500
ip link add link dummy0.500 name dummy0.500.100 type vlan proto 802.1Q id 100

ip -d link show dummy0.500.100 | grep -E 'vlan protocol|id '

# Cleanup
ip link del dummy0
```

## Production Failure Modes

### 1. Q-in-Q MTU Black Holes

Each 802.1ad/802.1Q tag adds 4 bytes. A full 1500-byte customer IP packet carrying an S-Tag and C-Tag requires an L2 frame size of **1526 bytes** (1500 payload + 14 Ethernet + 4 S-Tag + 4 C-Tag + 4 FCS). If intermediate switches run with a strict 1500/1522-byte L2 MTU, small pings (`ping -s 56`) succeed while TLS handshakes and bulk TCP transfers stall silently. Always set core trunk MTUs to at least **1526–9000 bytes** when enabling Q-in-Q.

### 2. Customer BPDU / L2 Control-Plane Leakage

If a customer sends STP BPDUs, LACP, or LLDP frames inside an un-tunneled Q-in-Q service, provider edge switches may process them against the provider's own control plane or drop them, breaking customer redundancy. Configure **Layer 2 Protocol Tunneling (L2PT)** on the provider edge so customer control frames are encapsulated across the core.

### 3. Missing `local-proxy-arp` in Isolated PVLANs

Operators deploy PVLANs to isolate tenants, then wonder why tenant A cannot reach tenant B's exposed service on the same `/24` through the firewall. Without `local-proxy-arp` on the Promiscuous router interface, ARP requests between same-subnet hosts never resolve.

### 4. Asymmetric PVLAN Trunk Mappings

Forgetting to map both the Primary VLAN and all Secondary VLANs on inter-switch trunks causes return traffic from the Promiscuous router (tagged with the Primary VLAN) to reach the host, while outbound host traffic (tagged with the Secondary VLAN) is dropped at the trunk.
