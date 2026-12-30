# Lesson 25 — Spanning Tree: Root Election, Port Roles and States

## Why this matters on the exam

Spanning Tree election exhibits (choosing the Root Bridge, Root Ports, Designated Ports, and Blocked/Alternate Ports) are guaranteed CCNA exam staples.

## What a loop does

Redundant Layer 2 links without loop prevention cause three immediate disasters because Ethernet frames have **no TTL**:
1. **Broadcast storm:** Broadcasts circle endlessly, saturating 100% of link bandwidth and switch CPU.
2. **MAC table instability:** Switches constantly rewrite the same MAC between ports.
3. **Multiple frame copies:** End hosts receive duplicated unicast frames.

## The idea

**Spanning Tree Protocol (STP, 802.1D / Rapid STP, 802.1w)** exchanges **BPDUs** (every 2 seconds) to logically block redundant paths while keeping them ready to wake up automatically if an active link fails.

## Four decisions

### Decision 1: Who is the root?
Every switch advertises a **Bridge ID (BID)** = `Priority (default 32768 + VLAN ID) + Base MAC Address`. The switch with the **lowest BID** wins **Root Bridge**. (Lowest priority wins first; lowest MAC breaks ties.)

### Decision 2: Which port of each switch leads to the root?
Every **non-root switch** elects exactly **one Root Port (RP)**—the port with the **lowest cumulative path cost** to the Root Bridge:

| Link Speed | IEEE Short Cost (Legacy) | IEEE Long Cost (802.1t) |
|---|---|---|
| `10 Mbps` | `100` | `2,000,000` |
| `100 Mbps` | `19` | `200,000` |
| `1 Gbps` | `4` | `20,000` |
| `10 Gbps` | `2` | `2,000` |

### Decision 3: Who serves each link?
Every Ethernet segment elects **one Designated Port (DP)**—the port on the switch with the lowest root path cost toward that segment. (**All ports on the Root Bridge are Designated Ports!**)

### Decision 4: The rest blocks
Any remaining port that is neither Root nor Designated becomes **Alternate / Blocking** (drops user frames, still listens for BPDUs).

### If there is a tie
When two paths tie on root cost, break ties in strict order:
1. Lowest **upstream neighbor Bridge ID**
2. Lowest **upstream neighbor Port ID** (priority `128` + port number, e.g., `128.1` beats `128.2`)
3. Lowest **local Port ID** (only if connected via hub)

### Worked example: VLAN 10 in NetCo
Three switches connected in a Gigabit triangle (`cost = 4` per link):
- `HQ-DIST1`: Priority `24576`, MAC `AAAA` → **Root Bridge** (both ports **DP**).
- `HQ-ACC1`: Priority `32768`, MAC `BBBB` → port to `HQ-DIST1` (cost 4) = **RP**.
- `HQ-ACC2`: Priority `32768`, MAC `CCCC` → port to `HQ-DIST1` (cost 4) = **RP**.
- On the link between `HQ-ACC1` and `HQ-ACC2`: both have equal root cost (`4`), so lowest BID (`BBBB` < `CCCC`) wins → `HQ-ACC1`'s port is **DP**, and `HQ-ACC2`'s port is **Alternate (BLK)**.

## Port states

| Classic 802.1D STP | Rapid 802.1w RSTP | Forwards Frames? | Learns MACs? |
|---|---|---|---|
| Disabled / Blocking / Listening | **Discarding** | No | No |
| Learning (15 s) | **Learning** | No | Yes |
| Forwarding | **Forwarding** | Yes | Yes |

## Why rapid is rapid

Classic 802.1D took **30–50 seconds** to converge (Max Age 20 s + Listening 15 s + Learning 15 s). **Rapid STP (802.1w / Rapid PVST+)** uses active **Proposal/Agreement handshakes** on point-to-point links and pre-computed **Alternate** ports to converge in **under 1–2 seconds**.

## Per VLAN: use both uplinks

Cisco **Rapid PVST+** runs a separate spanning tree per VLAN. You can make `HQ-DIST1` Root for **even VLANs** (`10, 20`) and `HQ-DIST2` Root for **odd VLANs** (`30, 99`), so both uplinks actively carry traffic instead of leaving one idle!

### Use case: one cable under the table

An office worker finds a loose Ethernet patch cord under a conference table and plugs both ends into two wall jacks on the same unmanaged mini-switch. Without STP/BPDU Guard, a broadcast storm takes down the entire floor in 3 seconds. With Rapid PVST+ enabled, one port blocks immediately and keeps the floor online.

## Summary

STP prevents Layer 2 loops through a deterministic 4-step election (Root Bridge → Root Port → Designated Port → Alternate/Blocking), with Rapid PVST+ delivering sub-second failover and per-VLAN load sharing.

## Key Takeaways

- **Lowest Bridge ID** (Priority, then MAC) wins Root Bridge; **all ports on the Root Bridge are Designated**.
- Tie-breakers after root path cost: **lowest sender BID → lowest sender Port ID**.
- RSTP replaces Blocking/Listening with **Discarding** and converges in ~1–2 seconds.

## Exercise

### Exercise 25 — Draw the spanning tree yourself

1. In Packet Tracer, connect `HQ-DIST1`, `HQ-ACC1`, and `HQ-ACC2` in a 3-switch triangle using Gigabit links.
2. Before checking the CLI, predict which switch is Root, which ports are RP/DP, and which single port is `BLK` (amber dot in Packet Tracer!).
3. Verify on all three switches with `show spanning-tree vlan 1`.

## Quiz

### Quiz 25 — Spanning tree concepts

1. Which switch becomes the Spanning Tree Root Bridge?
   - A. The switch with the highest IP address
   - B. The switch with the lowest Bridge ID (Priority + MAC)
   - C. The switch with the highest MAC address
   - D. The switch with the most active ports
2. On a Gigabit Ethernet link, what is the default IEEE short path cost?
   - A. `19`
   - B. `100`
   - C. `4`
   - D. `2`
3. What are the three port states in **Rapid STP (802.1w)**?
   - A. Blocking, Listening, Forwarding
   - B. Discarding, Learning, Forwarding
   - C. Disabled, Blocking, Learning
   - D. Listening, Learning, Forwarding
4. Two non-root switches have equal path cost (`4`) to the Root Bridge and share a link between them. How do they decide which end of that shared link becomes the Designated Port?
   - A. Higher IP address wins
   - B. Lower Bridge ID wins
   - C. Random backoff timer
   - D. Higher port number wins

### Quiz 25 — Answer key and explanations

1. **B** — Lowest Priority wins first; lowest base MAC address breaks any tie.
2. **C** — Short costs: `10M = 100`, `100M = 19`, `1G = 4`, `10G = 2`.
3. **B** — RSTP consolidates Disabled, Blocking, and Listening into **Discarding**, leaving Discarding, Learning, and Forwarding.
4. **B** — On a cost tie, the switch with the **lowest Bridge ID** wins Designated Port; the other side blocks.
