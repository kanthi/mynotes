---
title: 'Spanning Tree: Elections, Roles and Failure Analysis'
---

# Spanning Tree: Elections, Roles and Failure Analysis

Ethernet frames carry no Time-to-Live (TTL) field. When switches are wired with redundant physical links to survive cable cuts or port failures, any broadcast, unknown unicast, or multicast (BUM) frame circulates indefinitely, saturating links within milliseconds and thrashing MAC address tables. Spanning Tree Protocol (STP, IEEE 802.1D), Rapid STP (RSTP, IEEE 802.1w / 802.1Q-2022), and Multiple STP (MSTP, IEEE 802.1s) eliminate forwarding loops by computing a loop-free active tree across the Layer 2 topology while keeping redundant links in a blocking standby state.

![RSTP root bridge election, path cost calculation, and port role assignment across a three-switch triangle](../../images/diagram-rstp-election.svg)

## Bridge Identifiers and BPDU Structure

Every switch participating in spanning tree identifies itself using an 8-byte **Bridge ID (BID)**:

- **Bridge Priority (4 bits):** Configurable in multiples of `4096` (default `32768`).
- **Extended System ID (12 bits):** Encodes the VLAN ID (`1`–`4094`) in per-VLAN implementations (PVST+/Rapid-PVST+) or `0` in Common and Internal Spanning Tree (CIST).
- **Bridge MAC Address (48 bits):** The base chassis MAC address used as a tiebreaker.

Switches exchange **Bridge Protocol Data Units (BPDUs)** every `Hello Time` (default `2` seconds) using the well-known multicast destination MAC `01:80:C2:00:00:00` (IEEE 802.1D/w/s) or `01:00:0C:CC:CC:CD` (Cisco PVST+).

| BPDU Field | Size | Purpose |
| :--- | :--- | :--- |
| Protocol Version ID | 1 byte | `0` = STP (802.1D), `2` = RSTP (802.1w), `3` = MSTP (802.1s) |
| BPDU Type | 1 byte | `0x00` = Config BPDU, `0x80` = TCN, `0x02` = RSTP/MSTP BPDU |
| Flags | 1 byte | Encodes Topology Change (TC), Proposal, Port Role, Learning, Forwarding, Agreement |
| Root Identifier | 8 bytes | BID of the switch currently believed to be the Root Bridge |
| Root Path Cost | 4 bytes | Cumulative path cost from the transmitting bridge to the Root Bridge |
| Bridge Identifier | 8 bytes | BID of the switch transmitting this BPDU |
| Port Identifier | 2 bytes | Port priority (4 bits, multiples of `16`, default `128`) + Port number (12 bits) |
| Message Age / Max Age | 2 bytes each | Age of the BPDU (`0` at Root) and expiry threshold (default `20` s) |

> [!IMPORTANT]
> Always configure the Root Bridge priority explicitly (`4096` for primary, `8192` for secondary) on core or aggregation switches. Relying on the default `32768` priority causes the oldest switch with the lowest factory MAC address—often an access-layer switch—to win the election and pull all inter-VLAN and east-west traffic through an undersized uplink.

## The Election and Convergence Algorithm

Spanning tree evaluates every received BPDU against a strict 4-tuple hierarchy, where **lower values always win**:

1. **Lowest Root Bridge ID:** Determines which switch is the single Root Bridge for the tree.
2. **Lowest Root Path Cost:** Determines the shortest cumulative cost from a non-root switch to the Root Bridge.
3. **Lowest Sender Bridge ID:** Breaks ties when two upstream paths have equal Root Path Cost.
4. **Lowest Sender Port ID:** Breaks ties when two parallel links connect to the same upstream switch.
5. **Lowest Local Port ID:** Final tiebreaker on the receiving switch itself (never transmitted in BPDUs).

### Path Cost Standards

IEEE 802.1D-1998 used 16-bit short path costs (`100M = 19`, `1G = 4`, `10G = 2`), which cannot differentiate between 10G, 25G, 100G, and 400G links. Modern switches default to **32-bit long path costs** (IEEE 802.1t / 802.1Q-2022), calculated as `20,000,000,000 / link_speed_kbps`:

| Link Speed | 802.1D-1998 (Short) | 802.1t / 802.1Q-2022 (Long) |
| :--- | :--- | :--- |
| 100 Mbps | `19` | `200,000` |
| 1 Gbps | `4` | `20,000` |
| 10 Gbps | `2` | `2,000` |
| 25 Gbps | `1` | `800` |
| 100 Gbps | `1` | `200` |
| 400 Gbps | `1` | `50` |

> [!WARNING]
> Mixing short and long path cost modes in the same L2 domain causes suboptimal forwarding paths because a `1G` short cost (`4`) beats a `100G` long cost (`200`). Standardize on long path costs across all switches.

### Port Roles and States in RSTP

RSTP decouples port **role** (topology function) from port **state** (`Discarding`, `Learning`, `Forwarding`):

- **Root Port (RP):** The single port on a non-root switch with the best path to the Root Bridge. Always `Forwarding` in steady state.
- **Designated Port (DP):** The port on a network segment that advertises the superior BPDU onto that segment. Every port on the Root Bridge is a Designated Port.
- **Alternate Port:** A port receiving a superior BPDU from another switch (backup path to the Root Bridge). Held in `Discarding` state and promoted immediately if the Root Port fails.
- **Backup Port:** A port receiving a superior BPDU from the *same* switch (e.g., two ports connected to a dumb hub or looped back). Held in `Discarding` state.

Classic 802.1D STP relied on passive timers (`20s` Max Age + `15s` Listening + `15s` Learning = `50s` convergence). RSTP replaces timer-based waiting with an explicit **Proposal/Agreement handshake** on point-to-point full-duplex links:

1. When a link comes up, both switches set their ports to `Designated Discarding` and send a BPDU with the `Proposal` flag set.
2. The switch with the inferior BPDU recognizes the superior Root path, marks its port as the new `Root Port`, and **synchronizes** by placing all other non-edge Designated Ports into `Discarding` to prevent transient loops.
3. Once synchronized, it replies with an `Agreement` BPDU and transitions its Root Port directly to `Forwarding`.
4. The upstream switch receives the `Agreement` and transitions its Designated Port to `Forwarding`. The Proposal/Agreement wave propagates hop-by-hop down the tree in milliseconds.

Access ports connected to end hosts (`admin-edge` / PortFast) skip the Proposal/Agreement handshake and transition immediately to `Forwarding` because hosts do not bridge BPDUs.

## Runnable Lab: RSTP Election on Linux Bridges

You can observe RSTP elections and failover directly on a Linux host using network namespaces and `veth` pairs. The Linux kernel's built-in bridge (`ip link type bridge stp_state 1`) implements classic 802.1D STP; for full 802.1w RSTP, pair it with `mstpd`, or inspect 802.1D election mechanics directly with `bridge` and `ip`:

```bash
#!/usr/bin/env bash
set -euo pipefail

# Create 3 switch namespaces forming a triangle: sw1 -- sw2 -- sw3 -- sw1
for ns in sw1 sw2 sw3; do
  ip netns add "$ns"
  ip -n "$ns" link set lo up
done

# Helper to wire a veth pair between two namespaces
wire() {
  local ns1=$1 if1=$2 ns2=$3 if2=$4
  ip link add "$if1" netns "$ns1" type veth peer name "$if2" netns "$ns2"
  ip -n "$ns1" link set "$if1" up
  ip -n "$ns2" link set "$if2" up
}

wire sw1 eth12 sw2 eth21
wire sw2 eth23 sw3 eth32
wire sw3 eth31 sw1 eth13

# Create bridges with explicit STP priorities (sw1 = 4096, sw2 = 8192, sw3 = 32768)
declare -A prio=( [sw1]=4096 [sw2]=8192 [sw3]=32768 )
for ns in sw1 sw2 sw3; do
  ip -n "$ns" link add br0 type bridge stp_state 1 priority "${prio[$ns]}"
  ip -n "$ns" link set br0 up
done

ip -n sw1 link set eth12 master br0 && ip -n sw1 link set eth13 master br0
ip -n sw2 link set eth21 master br0 && ip -n sw2 link set eth23 master br0
ip -n sw3 link set eth32 master br0 && ip -n sw3 link set eth31 master br0

# Wait for 802.1D Listening -> Learning -> Forwarding (or use mstpd for sub-second RSTP)
sleep 35

for ns in sw1 sw2 sw3; do
  echo "=== $ns ==="
  ip -n "$ns" -d link show br0 | grep -E "bridge_id|root_id"
  bridge -n "$ns" -d link show | grep -E "eth|state"
done
```

Clean up the lab after inspection:

```bash
for ns in sw1 sw2 sw3; do
  ip netns del "$ns"
done
```

On `sw3`, `eth31` (facing `sw1`, priority `4096`) becomes the Root Port (`forwarding`), while `eth32` (facing `sw2`, priority `8192`) is placed in `blocking` state because `sw1`'s BID is lower than `sw2`'s BID.

## Failure Modes and Production Safeguards

Even correctly elected spanning trees fail catastrophically under specific physical or misconfiguration faults.

### Unidirectional Link Failure

If a fiber pair breaks in only one direction (e.g., `sw1` TX to `sw3` RX fails, while `sw3` TX to `sw1` RX remains up), `sw3` stops receiving BPDUs on its Alternate or Root Port. When `Max Age` (`3 * Hello` in RSTP = `6` seconds) expires, `sw3` assumes the upstream link is dead, promotes its blocking port to Designated Forwarding, and creates a permanent L2 loop.

- **Mitigation:** Enable **Loop Guard** on all non-edge inter-switch links (puts a port into `loop-inconsistent` blocking state instead of Designated Forwarding if BPDUs stop arriving) and **UDLD** (Unidirectional Link Detection) in aggressive mode on fiber uplinks.

### Rogue Root Bridge and BPDU Injection

An attacker or misconfigured lab switch plugged into an access port can advertise a BPDU with priority `0`, seizing the Root Bridge role and redirecting campus traffic through the access closet.

- **Mitigation:** Enable **BPDU Guard** on all edge/access ports (immediately `err-disable`s the port if any BPDU arrives) and **Root Guard** on distribution-to-access downlinks (rejects superior BPDUs from downstream switches, keeping the port in `root-inconsistent` blocking state until the superior BPDUs cease).

### TCN Storms and MAC Table Thrashing

In RSTP, any non-edge port transitioning to `Forwarding` triggers a Topology Change (TC) flag for `2 * Hello` (`4` seconds), instructing every switch in the domain to flush its MAC address table on all non-edge ports except the one receiving the TC. If an access port connected to a flapping server NIC lacks `admin-edge` (PortFast), every link bounce flushes the entire campus MAC table, turning unicast flows into flooded unknown unicast traffic.

- **Mitigation:** Configure `admin-edge` / `portfast` on every host-facing port so link transitions do not generate Topology Change notifications.

### STP in Modern Clos and EVPN Fabrics

In 2025–2026 data center designs, STP is eliminated from the leaf-spine fabric altogether by running Layer 3 ECMP (eBGP or OSPF) between leaf and spine switches and EVPN-VXLAN with Anycast Gateways for L2 extension. Where legacy STP-speaking access switches connect to an EVPN leaf pair, configure the leaf switches as a unified **STP Root** (or enable `bpdufilter` / `evpn-mh` split-horizon) so the fabric never forwards BPDUs across the VXLAN overlay.
