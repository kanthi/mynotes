---
title: Segment Routing, SRv6, and TI-LFA
---

# Segment Routing, SRv6, and TI-LFA

Traditional MPLS networks required separate signaling protocols—LDP for shortest-path labels and RSVP-TE for explicit traffic engineering—each maintaining soft-state per-LSP state on every transit router. **Segment Routing (SR)** eliminates per-flow state in the network core by encoding the forwarding path directly in the packet header as an ordered list of **Segment Identifiers (SIDs)** computed at the ingress node.

In 2025–2026 deployments, operators run either **SR-MPLS** (encoding SIDs as a stack of 20-bit MPLS labels) or **SRv6** (encoding SIDs as 128-bit IPv6 addresses inside an IPv6 packet, with or without a Segment Routing Header).

## SRv6 Network Programming and uSID Compression

SRv6 (RFC 8754 and RFC 8986) turns IPv6 addresses into programmable instructions. An SRv6 SID is a 128-bit address structured as `Locator : Function : Arguments`:

- **Locator:** Routable IPv6 prefix assigned to a node (advertised by IS-IS or OSPFv3) that steers packets to that node via standard shortest-path IPv6 forwarding.
- **Function:** Local behavior executed when the packet arrives at the node owning the Locator.
- **Arguments:** Optional metadata (such as flow or VRF context).

| SRv6 Behavior | Meaning | Use Case |
| :--- | :--- | :--- |
| **`End`** | Decrement `Segments Left` (SL), copy next SID to IPv6 `DA`, forward. | Node SID for strict/loose path steering. |
| **`End.X`** | Cross-connect directly to a specific L3 adjacency/interface. | Adjacency SID for TI-LFA repair or explicit link pinning. |
| **`End.DT4` / `End.DT6`** | Decapsulate outer IPv6/SRH header and look up inner IPv4/IPv6 packet in a specific VRF. | L3VPN / EVPN service termination at egress PE. |
| **`H.Encaps` / `H.Encaps.Red`** | Ingress encapsulation pushing an outer IPv6 header (and SRH if > 1 SID). | Ingress PE / Linux host steering traffic into SRv6 policy. |

### SRv6 uSID (Micro-SID) Compression

Uncompressed SRv6 stacks one 128-bit address per hop inside the Segment Routing Header (SRH), inflating headers by 16 bytes per SID and exceeding the header-parse depth of many merchant-silicon ASICs. **SRv6 uSID (RFC 9800)** solves this by packing up to six **16-bit micro-SIDs** inside a single 128-bit IPv6 Destination Address under a common 32-bit or 48-bit carrier block (e.g., `fc00:0000:0100:0200:0300::`). Each transit node reads its 16-bit instruction, shifts the remaining uSIDs left by 16 bits, and forwards using standard longest-prefix IPv6 lookup—achieving multi-hop traffic engineering with zero SRH overhead.

## TI-LFA: Sub-50 ms Post-Convergence Fast Reroute

When a link or node fails, waiting for IGP flooding and SPF recalculation takes hundreds of milliseconds. **Loop-Free Alternate (LFA)** pre-computes backup next-hops in the FIB, but classic LFA fails in asymmetric rings and partial meshes, and Remote LFA still cannot cover every topology.

**Topology-Independent Loop-Free Alternate (TI-LFA, RFC 9855)** guarantees **100% loop-free repair coverage** on any symmetric IGP topology—and crucially, steers traffic along the **exact post-convergence shortest path** rather than an arbitrary temporary detour, preventing transient congestion during failover.

![TI-LFA repair at the PLR](../../images/diagram-srv6-ti-lfa.svg)

For every destination, the Point of Local Repair (**PLR**) pre-computes two topological regions before any failure occurs:

- **P-Space (Extended P-Space):** Set of routers reachable from the PLR (or its direct neighbors) without traversing the protected link or node.
- **Q-Space:** Set of routers that can reach the destination along the post-convergence shortest path without traversing the protected link or node.

When the P-space and Q-space do not overlap directly, TI-LFA bridges the gap using **at most one or two repair SIDs** (typically a `Node SID` into Extended P-space followed by an `Adj-SID` / `End.X` across the boundary link into Q-space). The PLR pre-installs this repair list as a backup FIB entry; upon a link-down or BFD `Down` event, hardware switches traffic to the repair path in **under 50 ms**.

> [!NOTE]
> Because TI-LFA follows the **post-convergence path**, traffic does not shift twice (once to a suboptimal backup, then again after IGP SPF converges). When SPF finishes, the PLR simply drops the repair encapsulation and forwards natively along the same physical links.

## Runnable Linux SRv6 and FRRouting Examples

### Linux `iproute2` SRv6 Encapsulation and `End.DT4`

Linux has native kernel support for SRv6 (`CONFIG_IPV6_SEG6_LWTUNNEL`). You can test SRv6 steering and VRF decapsulation directly between Linux network namespaces:

```bash
# Enable SRv6 processing on transit and egress interfaces
sudo sysctl -w net.ipv6.conf.all.seg6_enabled=1
sudo sysctl -w net.ipv6.conf.eth1.seg6_enabled=1

# Ingress PE: encapsulate 10.20.0.0/24 via transit node fc00:0:2::1 to egress fc00:0:3::dt4
sudo ip -4 route add 10.20.0.0/24 encap seg6 mode encap segs fc00:0:2::1,fc00:0:3::dt4 dev eth1

# Egress PE: decapsulate fc00:0:3::dt4 and look up inner IPv4 packet in VRF table 100
sudo ip -6 route add fc00:0:3::dt4 encap seg6local action End.DT4 table 100 dev lo
```

### FRRouting IS-IS with SRv6 and TI-LFA

In FRRouting (`frr.conf`), enable SRv6 locators via `zebra` and activate TI-LFA protection under IS-IS:

```text
segment-routing
 srv6
  locators
   locator MAIN
    prefix fc00:0:1::/48 block-len 32 node-len 16 func-bits 16
   !
  !
 !
!
router isis CORE
 is-type level-2-only
 net 49.0001.0000.0000.0001.00
 metric-style wide
 segment-routing srv6
  locator MAIN
 !
 fast-reroute ti-lfa level-2
```

Verify programmed SRv6 locators and pre-computed TI-LFA backup paths:

```bash
sudo vtysh -c "show segment-routing srv6 locator" \
           -c "show isis fast-reroute summary" \
           -c "show ip route"
```

## Common Failure Modes

- **MTU Blackholes from Encapsulation Overhead:** Adding an outer 40-byte IPv6 header plus a 16-byte-per-SID SRH shrinks effective payload MTU. If core links remain at 1500 bytes without jumbo MTU (`9000` bytes) or Path MTU clamping, large TCP segments silently drop at the ingress `H.Encaps` node.
- **Asymmetric IGP Metrics Breaking TI-LFA Assumptions:** TI-LFA assumes symmetric or consistent IGP metrics when computing reverse SPTs for Q-space. Misconfigured asymmetric interface costs can cause a repair list to micro-loop if a downstream router's reverse view disagrees with the PLR.
- **ASIC SID-Depth Limits:** Older hardware switches support only 2–3 MPLS labels or a shallow SRH parse depth (e.g., 64–128 bytes). Exceeding the hardware stack limit forces packets to the CPU punt path or drops them silently—use SRv6 uSID compression or keep repair lists within 2 SIDs.
- **Missing `seg6_enabled` Sysctl on Linux Routers:** Linux drops incoming SRv6 packets by default unless `net.ipv6.conf.<iface>.seg6_enabled=1` is set on **every** transit interface receiving SRv6-encapsulated traffic.
