---
title: EVPN Control-Plane Intro
---

# EVPN Control-Plane Intro

Data-plane flood-and-learn VXLAN (covered in [VXLAN Data Plane](03-vxlan-data-plane.md)) relies on flooding ARP broadcasts and unknown unicast frames across every VTEP to discover where MAC addresses live. **Ethernet VPN (EVPN)**—standardized in [RFC 7432](https://datatracker.ietf.org/doc/html/rfc7432) and extended to VXLAN/NVGRE in [RFC 8365](https://datatracker.ietf.org/doc/html/rfc8365)—replaces data-plane flooding with **Multiprotocol BGP (MP-BGP)** control-plane distribution of MAC, IP, and VTEP reachability.

## MP-BGP EVPN Address Family

EVPN uses a dedicated MP-BGP address family:

- **AFI `25`** (L2VPN)
- **SAFI `70`** (EVPN)

Each leaf switch (or host-based VTEP running FRRouting) peers via MP-BGP—typically over eBGP or iBGP route reflectors on the underlay—and exchanges **EVPN Network Layer Reachability Information (NLRI)** routes. Just like L3VPNs, every tenant Layer 2 domain (**MAC-VRF** / EVI) carries:

- **Route Distinguisher (RD)**: A unique 8-byte prefix (commonly `<router-id>:<vni>`) that makes identical MAC/IP addresses in different tenants globally unique inside BGP.
- **Route Target (RT)**: An 8-byte extended community (commonly `<asn>:<vni>`) controlling which VTEPs import a given route into which local VNI bridge.
- **Encapsulation Extended Community (`0x08`)**: Signals VXLAN encapsulation (`tunnel-type = 8`) so receiving VTEPs program `bridge fdb` entries with the BGP next-hop as the remote VTEP IP.

## The Five Core EVPN Route Types

EVPN defines a single unified NLRI format whose **Route Type** byte determines the payload:

| Type | Name | Primary Purpose |
| :--- | :--- | :--- |
| **Type 1** | Ethernet Auto-Discovery (AD) | Multihoming mass withdrawal, aliasing, and split-horizon ([details](04b-evpn-multihoming-esi-df-election.md)) |
| **Type 2** | MAC/IP Advertisement | Advertises host MACs and optional `/32` or `/128` IPs for unicast forwarding and ARP suppression |
| **Type 3** | Inclusive Multicast Ethernet Tag (IMET) | Discovers all VTEPs participating in a VNI to build the BUM replication list |
| **Type 4** | Ethernet Segment (ES) | Discovers multihomed VTEP peers on a shared link and elects the Designated Forwarder |
| **Type 5** | IP Prefix Route | Advertises external or inter-subnet IP prefixes (`/0`–`/32`, `/0`–`/128`) for L3 routing ([details](04c-evpn-symmetric-irb-and-type5-routes.md)) |

### Type 3: Automatic BUM Replication Lists

When a VTEP configures VNI `10010`, it originates a **Type-3 IMET** route containing its VTEP loopback IP (the PMSI Tunnel Attribute with Ingress Replication) and imports Type-3 routes matching the VNI's Route Target. The control plane automatically programs the `00:00:00:00:00:00` flood entries into the VXLAN FDB—eliminating manual `bridge fdb append` commands and underlay PIM multicast.

### Type 2: MAC and MAC+IP Advertisement

When a host (`52:54:00:aa:bb:01`, `10.10.10.11`) attaches to Leaf-1:

1. Leaf-1's local bridge learns the MAC (and snoops ARP/ND to learn the IP).
2. FRRouting reads the netlink notification and originates a **Type-2** BGP EVPN route containing:
   - MAC address (`52:54:00:aa:bb:01`)
   - Optional IP address (`10.10.10.11`)
   - L2 VNI (`10010`) and optional L3 VNI
   - Next-hop (`10.0.0.1`, Leaf-1's VTEP IP)
   - **MAC Mobility** extended community (sequence number)
3. Leaf-2 imports the Type-2 route and programs `52:54:00:aa:bb:01 dst 10.0.0.1` directly into its kernel VXLAN FDB. Unicast traffic is routed to the exact remote VTEP from the very first packet without unknown-unicast flooding.

## ARP and ND Suppression

Broadcast ARP requests (`Who has 10.10.10.11?`) are a major source of east-west noise in large L2 overlays. Because Type-2 routes carry both the **MAC and IP** of every active host, VTEPs perform **ARP/ND suppression** locally:

1. Host A on Leaf-2 sends an ARP Request for `10.10.10.11`.
2. Leaf-2 intercepts the ARP frame before encapsulating it into the VXLAN BUM list.
3. Leaf-2 checks its local EVPN neighbor cache (populated by Leaf-1's Type-2 route) and replies directly to Host A with a proxy ARP Reply containing `52:54:00:aa:bb:01`.
4. Only if the IP is unknown in the EVPN control plane does Leaf-2 flood the ARP request over Type-3 IMET peers.

On Linux, ARP suppression is enabled per VXLAN port on the bridge via `bridge link set dev vxlan10010 neigh_suppress on`.

## MAC Mobility and Duplicate MAC Detection

When a VM live-migrates from Leaf-1 to Leaf-2, its MAC appears on Leaf-2 while Leaf-1 still holds the old FDB entry. EVPN resolves this deterministically using the **MAC Mobility Extended Community** (`sequence` counter):

- Leaf-1 originally advertised the MAC with `seq=0` (or no mobility community).
- Leaf-2 sees a local move for a MAC it previously learned remotely, increments the sequence number (`seq=1`), and re-advertises the Type-2 route.
- Leaf-1 receives `seq=1 > seq=0`, withdraws its stale route, and updates its FDB to point to Leaf-2.

If two hosts accidentally share the same MAC (a configuration loop or spoofing), the sequence number bounces rapidly between Leaf-1 and Leaf-2. EVPN **duplicate MAC detection** freezes the MAC after a threshold (typically 5 moves within 180 seconds in FRR) and logs an operator alert to prevent control-plane churn.

## Linux + FRRouting (FRR) Configuration Example

Configure the Linux VXLAN device with `nolearning` and `neigh_suppress` so FRR owns the control plane:

```bash
# Create VRF/bridge and VXLAN device for VNI 10010
ip link add br10010 type bridge
ip link set br10010 addrgenmode none
ip link set br10010 up

ip link add vxlan10010 type vxlan \
  id 10010 \
  local 10.0.0.1 \
  dstport 4789 \
  nolearning

ip link set vxlan10010 master br10010
ip link set vxlan10010 up

# Disable local flooding of learned MACs and enable proxy ARP/ND suppression
bridge link set dev vxlan10010 learning off
bridge link set dev vxlan10010 neigh_suppress on
```

Enable `l2vpn evpn` in `/etc/frr/frr.conf` using BGP unnumbered or loopback peering:

```text
router bgp 65101
 bgp router-id 10.0.0.1
 no bgp default ipv4-unicast
 neighbor SPINE peer-group
 neighbor SPINE remote-as external
 neighbor 10.0.0.254 peer-group SPINE
 neighbor 10.0.0.254 update-source lo
 !
 address-family l2vpn evpn
  neighbor SPINE activate
  advertise-all-vni
 exit-address-family
```

Verify learned EVPN routes and VNI state in `vtysh`:

```bash
sudo vtysh -c "show bgp l2vpn evpn"
sudo vtysh -c "show evpn vni 10010"
sudo vtysh -c "show evpn mac vni 10010"
sudo vtysh -c "show evpn arp-cache vni 10010"
```

## Failure Modes

- **Leaving `learning on` on the VXLAN interface**: If kernel data-plane learning remains enabled alongside EVPN, stale data-plane FDB entries can conflict with BGP-programmed entries during VM migrations. Always set `nolearning` on the `vxlan` interface and `learning off` on its bridge port.
- **RT/RD mismatch across VTEPs**: If Leaf-1 and Leaf-2 derive different Route Targets for VNI `10010` (for example, due to different ASNs with auto-RT `ASN:VNI` in an eBGP fabric), Type-2 and Type-3 routes are rejected on import. Use `advertise-all-vni` with consistent `autort` or explicit `route-target both <rt>` per VNI, and check `show bgp l2vpn evpn route` for unimported routes.
- **Silent ARP suppression blackholes**: If a host sends traffic using a silent/static IP without ever sending an ARP or GARP packet, the VTEP never learns its IP for Type-2 advertisement, and `neigh_suppress on` may fail to answer. Ensure hosts send GARP on boot or configure `bridge fdb` / static ARP entries for silent appliances.
- **eBGP next-hop rewriting**: In eBGP spine-leaf topologies, spine route-servers/switches must **not** overwrite `next-hop` to their own IP when reflecting EVPN routes (`neighbor LEAF next-hop-unchanged` in FRR). Otherwise all VXLAN traffic hairpins through the spine's loopback instead of going leaf-to-leaf.
