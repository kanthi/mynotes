---
title: 'EVPN Symmetric IRB and Type-5 IP Prefix Routes'
---

# EVPN Symmetric IRB and Type-5 IP Prefix Routes

Layer 2 VXLAN/EVPN keeps hosts in the same subnet reachable across a spine-leaf fabric, but production multi-tenant fabrics also need inter-subnet routing—between `10.10.10.0/24` (Web) and `10.10.20.0/24` (DB) inside a tenant VRF, and north-south to external routers. **Integrated Routing and Bridging (IRB)** with **Symmetric IRB** and **EVPN Type-5 IP Prefix Routes** ([RFC 9135](https://datatracker.ietf.org/doc/html/rfc9135), [RFC 9136](https://datatracker.ietf.org/doc/html/rfc9136)) solves both without hairpinning traffic through centralized core routers.

![EVPN-VXLAN Symmetric IRB inter-subnet packet walkthrough](../../images/diagram-evpn-symmetric-irb.svg)

## Anycast Gateway and Asymmetric vs. Symmetric IRB

Every leaf switch hosting a tenant subnet configures an **Anycast Gateway**: the exact same virtual IP (e.g., `10.10.10.1/24`) and virtual MAC (e.g., `00:00:5e:00:01:01`) on its local Switched Virtual Interface (SVI). A host always ARPs locally for its default gateway and receives an immediate response from its attached leaf, even after VM live migration.

When Leaf-1 routes a packet from Subnet A (`10.10.10.11`) to Subnet B (`10.10.20.22`) on Leaf-2, two IRB models exist:

| Aspect | Asymmetric IRB | Symmetric IRB |
| :--- | :--- | :--- |
| **Routing happens on** | Ingress leaf only (egress leaf bridges) | Both ingress and egress leaves (route-bridge-route) |
| **VXLAN tunnel VNI** | Destination L2 VNI (`10020`) | Shared tenant **L3 VNI** (`50001`) |
| **Leaf VNI scale** | Every leaf must instantiate *all* tenant L2 VNIs | Leaves only instantiate L2 VNIs for locally attached subnets + 1 L3 VNI per VRF |
| **Production status** | Legacy / small fabrics | Standard 2025–2026 data-center architecture |

Because Asymmetric IRB forces every leaf to carry every tenant subnet's ARP/MAC table even when no local host uses that subnet, large fabrics standardize on **Symmetric IRB**.

## Symmetric IRB Packet Walkthrough

In Symmetric IRB, each tenant **VRF** is assigned one dedicated **L3 VNI** (e.g., `50001`) backed by an internal transit bridge and SVI on every leaf participating in that VRF. Every leaf advertises its **Router's MAC (RMAC)** in the BGP EVPN extended community alongside Type-2 and Type-5 routes.

Tracing a packet from Host A (`10.10.10.11`, on Leaf-1, VNI `10010`) to Host B (`10.10.20.22`, on Leaf-2, VNI `10020`):

1. **Host A -> Leaf-1 (L2)**: Host A sends an Ethernet frame with `Dst MAC = 00:00:5e:00:01:01` (Anycast Gateway) and `Dst IP = 10.10.20.22`.
2. **Ingress L3 Lookup (Leaf-1)**: Leaf-1 terminates L2 on `br10010`, enters `vrf-tenant1`, and looks up `10.10.20.22`. It matches a `/32` host route learned from Leaf-2's **Type-2 MAC+IP** advertisement, pointing to `next-hop 10.0.0.2` (Leaf-2), `L3VNI 50001`, and `RMAC = <Leaf-2 RMAC>`.
3. **VXLAN Encapsulation (L3VNI)**: Leaf-1 decrements the inner IP TTL, rewrites the **inner** Ethernet header to `Src MAC = <Leaf-1 RMAC>`, `Dst MAC = <Leaf-2 RMAC>`, and encapsulates the packet into VXLAN with **VNI = `50001`** toward `10.0.0.2`.
4. **Underlay Transit**: Spine routers forward the outer UDP `4789` packet purely on outer IP `10.0.0.2`.
5. **Egress L3 Lookup (Leaf-2)**: Leaf-2 decapsulates VNI `50001`, verifies `Inner Dst MAC == <Leaf-2 RMAC>`, and hands the inner IP packet to `vrf-tenant1`.
6. **Delivery to Host B (L2)**: Leaf-2 looks up `10.10.20.22` in `vrf-tenant1`, resolves the connected route on SVI `br10020`, decrements TTL again, rewrites `Src MAC = 00:00:5e:00:01:01`, `Dst MAC = <Host B MAC>`, and transmits out the local access port.

> [!NOTE]
> Both ingress and egress leaves perform an IP lookup in the tenant VRF—hence *Symmetric* IRB. The inner Ethernet header inside an L3VNI packet carries **Router MACs**, never host MACs.

## EVPN Type-5 IP Prefix Routes

Type-2 routes carry `/32` (IPv4) or `/128` (IPv6) host routes learned from ARP/ND snooping. They cannot represent summarized prefixes, external routes from a WAN/firewall, or Kubernetes Pod CIDRs behind a worker node. **EVPN Type-5 (IP Prefix Route)** ([RFC 9136](https://datatracker.ietf.org/doc/html/rfc9136)) fills this gap by carrying arbitrary `(prefix/length, GW IP, L3VNI, RMAC)` tuples inside MP-BGP EVPN.

Common Type-5 use cases:

- **Border-Leaf North-South Routing**: A border leaf peers via eBGP/OSPF with a WAN router or firewall inside `vrf-tenant1`, receives `0.0.0.0/0` or `198.51.100.0/24`, and redistributes it as an EVPN **Type-5** route with `L3VNI 50001` to all compute leaves.
- **Subnet Summarization**: Leaves advertise connected subnet prefixes (e.g., `10.10.10.0/24`) as Type-5 routes so silent hosts that have not yet sent ARP are still reachable from other subnets (the egress leaf triggers ARP resolution upon receiving the L3VNI packet).
- **Container / Overlay Interconnect**: Bare-metal nodes running BGP CNI (Cilium/Calico) peer with their Top-of-Rack leaf inside a VRF; the leaf exports Pod CIDRs (`10.244.12.0/24`) as Type-5 routes across the fabric.

## Linux VRF + FRRouting Symmetric IRB Configuration

On Linux, each tenant VRF maps to a kernel `vrf` device, an L3VNI bridge (`br-l3-50001`) + `vxlan50001`, and per-subnet L2 bridges with Anycast Gateway `macvlan` interfaces:

```bash
# 1. Create Tenant VRF
ip link add vrf-t1 type vrf table 1001
ip link set vrf-t1 up

# 2. Create L3VNI bridge and VXLAN device (VNI 50001)
ip link add br-l3-50001 type bridge
ip link set br-l3-50001 master vrf-t1
ip link set br-l3-50001 addrgenmode none
ip link set br-l3-50001 up

ip link add vxlan50001 type vxlan \
  id 50001 \
  local 10.0.0.1 \
  dstport 4789 \
  nolearning
ip link set vxlan50001 master br-l3-50001
ip link set vxlan50001 up
bridge link set dev vxlan50001 learning off
bridge link set dev vxlan50001 neigh_suppress on

# 3. Create L2 subnet bridge (VNI 10010) + Anycast Gateway macvlan
ip link add br10010 type bridge
ip link set br10010 master vrf-t1
ip link set br10010 up

ip link add link br10010 name anycast-10010 \
  address 00:00:5e:00:01:01 type macvlan mode private
ip link set anycast-10010 master vrf-t1
ip addr add 10.10.10.1/24 dev anycast-10010
ip link set anycast-10010 up
```

Bind the L3VNI to the VRF in `/etc/frr/frr.conf` and advertise IPv4/IPv6 prefixes into EVPN:

```text
vrf vrf-t1
 vni 50001
exit-vrf
!
router bgp 65101
 address-family l2vpn evpn
  advertise-all-vni
 exit-address-family
!
router bgp 65101 vrf vrf-t1
 bgp router-id 10.0.0.1
 !
 address-family ipv4 unicast
  redistribute connected
 exit-address-family
 !
 address-family l2vpn evpn
  advertise ipv4 unicast
 exit-address-family
```

Verify the L3VNI RMAC, VRF routing table, and Type-5 prefixes:

```bash
sudo vtysh -c "show evpn vni 50001"
sudo vtysh -c "show ip route vrf vrf-t1"
sudo vtysh -c "show bgp l2vpn evpn route type 5"
```

## Failure Modes

- **Missing `vni <l3vni>` in FRR or missing `br-l3` SVI**: If the kernel L3VNI bridge/VXLAN device is down or lacks an `ip link set ... master vrf-t1`, Type-5 and Type-2 L3 routes appear in BGP but fail to install into `ip route show vrf vrf-t1` (or install with `dead`/blackhole next-hops).
- **Anycast Gateway MAC conflict**: If two different subnets on the same leaf share the same `macvlan` MAC *without* `addrgenmode none` or unique link-local IPv6 addresses, Linux neighbor/IPv6 DAD can trigger duplicate-address errors. Disable IPv6 DAD on Anycast SVIs or assign distinct virtual MACs per SVI (`00:00:5e:00:01:01`, `00:00:5e:00:01:02`).
- **MTU drops on inter-subnet L3VNI traffic**: Remember that L3VNI encapsulation still adds 50 bytes (IPv4) or 70 bytes (IPv6) on top of the inner routed frame. Ensure `br-l3-50001` and `vxlan50001` inherit a 1500+ inner MTU while the underlay NIC/fabric carries >= 1550/9000 bytes.
- **ARP/Type-2 timing race on silent hosts**: If a host moves or boots silently, Type-5 subnet routes deliver the first packet to the egress leaf, which then ARPs locally; ensure `neigh_suppress on` and local proxy ARP/ND do not suppress legitimate local ARP probes on the egress SVI.
