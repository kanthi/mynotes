---
title: Loop Prevention
---

# Loop Prevention

Unlike IP packets, which carry an 8-bit TTL that decrements at every router hop, Ethernet frames have **no TTL field**. If two switches are connected in a closed loop without loop prevention, a single broadcast frame (such as an ARP request) circulates forever—multiplying on every pass until it saturates every link, pegs switch CPUs, and overwrites MAC forwarding tables faster than hosts can communicate.

## Why Loops Destroy Layer 2 Networks

A physical L2 loop triggers three simultaneous failures:
1. **Broadcast Storm**: Broadcast, multicast, and unknown-unicast frames loop endlessly, consuming 100% of link bandwidth within milliseconds.
2. **MAC Table Thrashing**: As the same frame loops around the ring, each switch sees the source MAC arrive on alternating ports and constantly rewrites its FDB entry.
3. **Duplicate Frame Delivery**: Unicast frames that escape before FDB corruption arrive multiple times at the destination, breaking upper-layer protocols.

## Spanning Tree Protocols: RSTP and MSTP

Classic L2 networks prevent loops by running **Rapid Spanning Tree Protocol (RSTP, IEEE 802.1w)** or **Multiple Spanning Tree Protocol (MSTP, IEEE 802.1s)**, which logically block redundant links into a loop-free tree.

### How RSTP Converges

1. **Root Bridge Election**: Switches exchange Bridge Protocol Data Units (BPDUs, multicast `01:80:c2:00:00:00`) every 2 seconds. The switch with the lowest **Bridge ID** (`priority + MAC`, default priority `32768`) becomes the Root Bridge.
2. **Port Roles**:
   - **Root Port (RP)**: Each non-root switch's single best path (lowest cumulative path cost) toward the Root Bridge.
   - **Designated Port (DP)**: The port on each shared segment with the lowest cost back to the Root Bridge.
   - **Alternate / Backup Port**: Redundant ports placed in the **Discarding** state to break loops, ready to take over in < 1 second via RSTP Proposal/Agreement handshakes if the active path fails.

### Essential STP Hardening Guards

Leaving STP at factory defaults exposes the network to outages from misplugged cables or rogue switches:

| Guard | Where Applied | What It Prevents |
| :--- | :--- | :--- |
| **Edge / PortFast** | Host-facing access ports | Skips 30s forwarding delay so DHCP/PXE succeed immediately on link-up |
| **BPDU Guard** | Host-facing access ports | Err-disables a port immediately if an unexpected BPDU arrives (e.g., someone plugs in a desktop switch or loops a patch cable) |
| **Root Guard** | Downstream distribution/access ports | Ignores superior BPDUs from downstream switches, preventing a newly added switch from hijacking the Root Bridge role |
| **Loop Guard / UDLD** | Switch-to-switch uplinks | Prevents a blocked Alternate port from transitioning to Forwarding if a unidirectional fiber failure stops BPDUs from arriving |

> [!CAUTION]
> Always set the intended core switches' STP priorities explicitly (`4096` for primary root, `8192` for secondary root). Leaving all switches at default `32768` causes the switch with the *oldest, lowest MAC address*—often an ancient access switch in a closet—to win Root Bridge election.

## Modern 2025–2026 Alternatives: Eliminating STP in Fabrics

STP's fundamental flaw is that it **disables redundant bandwidth**: in a triangle of switches, one link sits idle in Discarding. Modern data-center and campus designs avoid STP on uplinks altogether:

- **MLAG / MC-LAG**: Pairs two ToR or distribution switches so downstream switches and servers connect via active-active LACP (`802.3ad`). Because LACP treats both uplinks as a single logical port, STP sees no loop and forwards on both links simultaneously.
- **L3 Leaf-Spine with BGP EVPN-VXLAN**: Every fabric link is a routed Layer 3 point-to-point interface (`/31` or IPv6 unnumbered). ECMP utilizes 100% of spine uplinks, while EVPN extends Layer 2 segments as an overlay without running STP across the fabric.

## Hands-On: Inspecting and Hardening STP on a Linux Bridge

```bash
#!/usr/bin/env bash
set -euo pipefail

# Create an STP-enabled Linux bridge
ip link add br-stp type bridge stp_state 1 priority 4096 forward_delay 200 hello_time 200
ip link set br-stp up

# Attach a dummy host port and enable Edge (fast) + BPDU Guard
ip link add dummy-host type dummy && ip link set dummy-host up
ip link set dummy-host master br-stp
bridge link set dev dummy-host guard on fastleave on

# Inspect STP bridge ID, root port, and per-port states
bridge -d link show dev dummy-host
ip -d link show dev br-stp | grep -E 'stp_state|priority|root_id'

# Cleanup
ip link del br-stp
ip link del dummy-host
```

## Production Failure Modes

### 1. Unidirectional Link Failure (Silent Loop)

If the RX fiber strand breaks on an uplink while TX remains up (or an SFP fails asymmetrically), the downstream switch stops receiving BPDUs on its Alternate port. After `MaxAge` (20 seconds), STP assumes the upstream switch died and moves the Alternate port to **Forwarding**—creating an instant L2 loop because traffic still flows the other direction. **Loop Guard** (and **UDLD** on fiber uplinks) keeps the port in `loop-inconsistent` (blocking) rather than forwarding.

### 2. TCN (Topology Change Notification) Storms

Every time an un-guarded access port flaps (e.g., a user's docking station sleeping/waking), STP floods a **TCN** across the entire Layer 2 domain, temporarily dropping every switch's MAC aging timer from 300s to `Forward Delay` (15s) and causing unnecessary unicast flooding. Marking all host ports as **Edge / PortFast** suppresses TCN generation on host link flaps.

### 3. Broadcast Storms on Unmanaged/Virtual Switches

Software bridges (Docker, libvirt, Open vSwitch, hypervisor vSwitches) often ship with STP disabled by default. Connecting two vSwitches to two physical ports on the same VLAN without LACP or STP creates an immediate broadcast storm. Enable **BUM Storm Control** (capping broadcast/multicast/unknown-unicast to e.g. 5–10% of port bandwidth) on access switch ports as a last-line circuit breaker.
