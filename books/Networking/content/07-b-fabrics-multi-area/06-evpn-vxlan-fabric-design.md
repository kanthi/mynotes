---
title: 'EVPN-VXLAN Fabric Design: IRB, Anycast Gateway, and Route Types'
---

# EVPN-VXLAN Fabric Design: IRB, Anycast Gateway, and Route Types

Ethernet VPN (EVPN, RFC 7432 / RFC 8365) with VXLAN data-plane encapsulation replaces flood-and-learn Layer 2 switching with a BGP control plane. Instead of flooding unknown unicast and ARP across a data center, leaf switches (VTEPs) advertise MAC addresses, MAC-IP bindings, and IP prefixes as structured BGP NLRI, enabling active-active multi-homing, distributed anycast gateways, and multi-tenant L2/L3 segmentation over an IP Clos underlay.

![VXLAN EVPN overlay over leaf-spine underlay](../../images/diagram-vxlan-evpn.svg)

## VXLAN Data Plane and Encapsulation Overhead

VXLAN (RFC 7348) encapsulates an inner Ethernet frame inside a UDP/IPv4 (or IPv6) outer header:

- **Outer Ethernet**: 14 bytes (18 with 802.1Q)
- **Outer IPv4**: 20 bytes (Protocol 17 = UDP; source/destination are VTEP loopbacks)
- **Outer UDP**: 8 bytes (Destination port `4789`; source port is a hash of the inner 5-tuple for underlay ECMP entropy)
- **VXLAN Header**: 8 bytes (24-bit VNI identifying the Layer 2 broadcast domain or Layer 3 VRF)

Total encapsulation overhead is **50 bytes** (54 bytes with outer VLAN tag). Every underlay link in the Clos must configure an MTU of at least `1550` bytes—and `9216` bytes in production—to carry standard 1500-byte or jumbo 9000-byte tenant frames without fragmentation.

> [!IMPORTANT]
> Never rely on underlay IP fragmentation for VXLAN packets. Switch ASICs either drop oversized VXLAN frames or punt them to the CPU, collapsing throughput.

## EVPN Route Types in Production

EVPN defines a single AFI/SAFI (`AFI 25 / SAFI 70`, `l2vpn evpn`) with distinct route types for Layer 2 and Layer 3 control-plane signaling:

| Route Type | Name | What It Carries | Primary Role |
| :--- | :--- | :--- | :--- |
| **Type 1** | Ethernet Auto-Discovery (EAD) | ESI, Ethernet Tag, MPLS/VXLAN label | Fast convergence (mass-withdraw) and aliasing for active-active ESI multi-homing |
| **Type 2** | MAC / IP Advertisement | MAC address, optional IP, L2 VNI (and L3 VNI for IRB), ESI | Eliminates unknown-unicast flooding; populates ARP/ND suppression tables |
| **Type 3** | Inclusive Multicast Ethernet Tag (IMET) | Originating VTEP IP, PMSI tunnel attribute (VNI) | Builds head-end replication (HER) lists for BUM (Broadcast, Unknown Unicast, Multicast) traffic |
| **Type 4** | Ethernet Segment (ES) | ESI, Originating Router IP | Elects the Designated Forwarder (DF) per ESI so only one leaf forwards BUM traffic to a multi-homed host |
| **Type 5** | IP Prefix Route | IP prefix/length, L3 VNI, Gateway IP, Router MAC (`rmac`) | Advertises external subnets, silent hosts, and inter-subnet routed prefixes across VRFs |

## Asymmetric vs. Symmetric IRB

Integrated Routing and Bridging (IRB) routes traffic between different tenant VLANs (L2 VNIs) across the fabric.

### Asymmetric IRB

In **asymmetric IRB**, the ingress leaf performs both L2 bridging and L3 routing, then bridges the packet across the VXLAN tunnel using the **destination** L2 VNI:

1. Host A (VLAN 10, VNI 10010) on Leaf 1 sends a packet to Host B (VLAN 20, VNI 10020) on Leaf 2.
2. Leaf 1 routes the packet from VNI 10010 to VNI 10020 locally, encapsulates it with VNI `10020`, and sends it to Leaf 2.
3. Leaf 2 decapsulates VNI `10020` and bridges the frame directly to Host B.

**Limitation**: Every leaf must instantiate *every* L2 VNI for every tenant—even if no host in VLAN 20 is attached to Leaf 1. This exhausts hardware VLAN/VNI scale on large fabrics.

### Symmetric IRB (2025–2026 Production Standard)

In **symmetric IRB**, every tenant VRF is assigned a dedicated **L3 VNI** (for example, `100999`). Both ingress and egress leaves perform a route lookup:

1. Leaf 1 routes the packet from local VLAN 10 into tenant VRF `TENANT-A`, encapsulates it with the **L3 VNI (`100999`)**, sets the inner destination MAC to Leaf 2's **Router MAC (`rmac`)** learned from EVPN Type-2/Type-5 extended communities, and forwards it over the underlay.
2. Leaf 2 decapsulates L3 VNI `100999`, sees its own `rmac`, performs an L3 lookup in `TENANT-A`, rewrites the L2 header to Host B's MAC, and delivers it out of VLAN 20.

Because Leaf 1 only needs the L2 VNIs of locally attached hosts plus the shared L3 VNI, symmetric IRB scales to thousands of tenants and subnets.

## Distributed Anycast Gateway

Every leaf participating in a tenant subnet shares the **exact same virtual IP and virtual MAC** on its Switched Virtual Interface (SVI / IRB interface):

```text
Leaf 1 (VLAN 10 SVI): ip address 10.10.10.1/24, mac 00:00:5e:00:01:01
Leaf 2 (VLAN 10 SVI): ip address 10.10.10.1/24, mac 00:00:5e:00:01:01
```

- **Optimal east-west routing**: A VM or bare-metal server always hits its local leaf for its default gateway, eliminating hairpinned traffic through centralized core routers.
- **Seamless VM/container mobility**: When a workload migrates from Leaf 1 to Leaf 2, its ARP cache for `10.10.10.1 -> 00:00:5e:00:01:01` remains valid without sending a gratuitous ARP.
- **ARP/ND suppression**: Leaves intercept host ARP requests for remote IPs and answer locally using EVPN Type-2 MAC/IP entries, preventing ARP broadcasts from crossing the underlay.

## Runnable FRR Symmetric IRB Configuration

The following Linux + FRRouting configuration implements a leaf VTEP (`10.255.1.1`) with tenant VRF `vrf-red` (L3 VNI `104000`) and local bridge `br100` (L2 VNI `10100`, anycast gateway `10.10.10.1/24`).

### Linux Kernel VRF, Bridge, and VXLAN Interfaces

```bash
# Create tenant L3 VRF and L3 VXLAN interface
ip link add vrf-red type vrf table 1001
ip link set vrf-red up

ip link add br-l3-104000 type bridge stp_state 0
ip link set br-l3-104000 master vrf-red addrgenmode none up

ip link add vxlan104000 type vxlan id 104000 dstport 4789 local 10.255.1.1 nolearning
ip link set vxlan104000 master br-l3-104000 addrgenmode none up
ip link set dev vxlan104000 type bridge_slave neigh_suppress on learning off

# Create tenant L2 bridge, L2 VXLAN, and distributed anycast gateway SVI
ip link add br100 type bridge stp_state 0
ip link set br100 master vrf-red up
ip link set dev br100 address 00:00:5e:00:01:01
ip addr add 10.10.10.1/24 dev br100

ip link add vxlan10100 type vxlan id 10100 dstport 4789 local 10.255.1.1 nolearning
ip link set vxlan10100 master br100 addrgenmode none up
ip link set dev vxlan10100 type bridge_slave neigh_suppress on learning off
```

### FRR Control Plane (`frr.conf`)

```text
vrf vrf-red
 vni 104000
exit-vrf
!
router bgp 65101
 bgp router-id 10.255.1.1
 neighbor SPINES peer-group
 neighbor SPINES remote-as external
 neighbor eth1 interface peer-group SPINES
 neighbor eth2 interface peer-group SPINES
 !
 address-family l2vpn evpn
  neighbor SPINES activate
  advertise-all-vni
 exit-address-family
!
router bgp 65101 vrf vrf-red
 !
 address-family ipv4 unicast
  redistribute connected
 exit-address-family
 !
 address-family l2vpn evpn
  advertise ipv4 unicast
 exit-address-family
```

Verify Type-2, Type-3, and Type-5 route exchange on the leaf:

```bash
vtysh -c "show bgp l2vpn evpn"
vtysh -c "show evpn vni"
vtysh -c "show evpn arp-cache vni 10100"
```

## EVPN Failure-Mode Analysis

| Failure Mode | Symptom | Root Cause | Fix |
| :--- | :--- | :--- | :--- |
| **MAC mobility loop / freeze** | Host loses connectivity intermittently; `Duplicate MAC` logged | Two hosts share a MAC (or a buggy hypervisor/NIC flaps ports) triggering EVPN MAC mobility damping | Inspect `show evpn mac vni <vni> duplicate`; fix the dual-active host port or configure LACP/ESI |
| **Type-5 routes missing on remote leaves** | Intra-VLAN works, inter-subnet routing fails | `vrf <name> vni <l3-vni>` missing, or `advertise ipv4 unicast` omitted under `address-family l2vpn evpn` | Bind the L3 VNI to the VRF and verify `show bgp l2vpn evpn route type prefix` |
| **ARP suppression blackhole** | Host ARP times out for a newly migrated or silent VM | `neigh_suppress on` blocks broadcast ARP, but the silent host has not sent traffic to trigger Type-2 learning | Enable ARP/ND probe or `advertise-svi-ip`, or trigger a gratuitous ARP on workload boot |
| **BUM traffic duplicated on ESI** | Multi-homed host receives two copies of every broadcast | Both leaves elected themselves DF due to mismatched ESI or clock/BGP-ID race | Verify identical 10-byte ESI on both leaves and check `show evpn es` for DF election state |

> [!WARNING]
> In eBGP EVPN fabrics (spines as eBGP peers for `l2vpn evpn`), spines must disable next-hop-self (`no neighbor LEAVES next-hop-self` / `unchanged`) so the originating leaf's VTEP loopback remains the BGP next-hop in EVPN routes.
