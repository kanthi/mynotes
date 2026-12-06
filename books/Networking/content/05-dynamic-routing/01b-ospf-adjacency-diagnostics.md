---
title: OSPF Adjacencies and Database Troubleshooting
---

# OSPF Adjacencies and Database Troubleshooting

When an OSPF-routed path disappears or traffic loops, the root cause sits in one of two places: the **neighbor adjacency state machine** failed to reach `Full`, or the **Link-State Database (LSDB)** contains inconsistent or unresolvable LSAs. Isolating which layer broke turns minutes of guesswork into a deterministic three-command check.

## The OSPF Neighbor State Machine

Every OSPF adjacency progresses through a strict Finite State Machine (FSM) defined in RFC 2328 Section 10.1. Each transition proves that a specific bidirectional capability is working on the wire.

![OSPF neighbor state machine and common stuck states](../../images/diagram-ospf-fsm-stuck-states.svg)

| State | Meaning | What Must Succeed to Advance |
| :--- | :--- | :--- |
| `Down` | No recent `Hello` received. | Router sends multicast `Hello` (`224.0.0.5` / `ff02::5`). |
| `Attempt` | NBMA-only unicast polling. | Peer responds to unicast `Hello`. |
| `Init` | Peer's `Hello` received, but our Router ID is absent from its `Neighbor` list. | Peer receives our `Hello` and lists our Router ID. |
| `2-Way` | Bidirectional `Hello` confirmed (our Router ID is in peer's `Hello`). | On `broadcast`, DR/BDR election completes; `DROther` peers intentionally stop here. |
| `ExStart` | Master/Slave role and initial DBD sequence number negotiation. | Both sides agree on interface MTU and Master/Slave via empty DBD packets. |
| `Exchange` | Routers exchange DBD summaries of their LSDB headers. | All DBD packets acknowledged without sequence or flag errors. |
| `Loading` | Routers send LSRs for missing or newer LSAs and receive LSUs. | Outstanding LSR list drains to zero. |
| `Full` | LSDBs are synchronized; neighbor link is advertised in Type 1 Router LSA. | Ongoing `Hello` keepalives and LSA refreshes (`LSRefreshTime` = 1800 s). |

## Diagnosing Stuck Neighbor States

### Stuck in `Init`

One-way communication exists: you receive the peer's `Hello`, so your inbound path works, but the peer does not include your Router ID in its `Hello`.

- **Control-plane ACL or firewall:** `iptables`/`nftables` or a switch CoPP policy dropping inbound/outbound IP protocol 89 (`224.0.0.5` or `ff02::5`).
- **Asymmetric L2 forwarding or VLAN tagging:** One side sends tagged frames while the other expects untagged frames, or a unidirectional fiber break exists.
- **Verify on Linux:**

```bash
sudo tcpdump -ni eth1 -vvv proto 89
```

Confirm that `Hello` packets appear in **both** directions and that the peer's `Neighbor` field eventually echoes your `Router ID`.

### Stuck in `2-Way`

On a `broadcast` network, `DROther` routers intentionally remain in `2-Way` with each other—they only form `Full` adjacencies with the DR and BDR.

- **Abnormal `2-Way`:** If **all** routers on a segment have `ip ospf priority 0`, no DR can be elected, and every router stays in `2-Way` forever.
- **Unintended DR election on P2P links:** If a `/31` link is left at default `broadcast`, both routers wait 40 seconds (`Wait` timer) before electing a DR. Change both ends to `point-to-point`.

### Stuck in `ExStart` or `Exchange`

This is the classic **MTU mismatch** signature. During `ExStart`, each router embeds its interface IP MTU in the DBD packet. If a router receives a DBD advertising an MTU larger than its own interface MTU, it drops the packet and retransmits its own initial DBD until the adjacency resets.

- **Fix the root cause:** Align L2/L3 MTU across both endpoints (for example, `9000` bytes on both router ports and any intermediate switches).
- **Emergency workaround:** `ip ospf mtu-ignore` disables the MTU check in DBD packets, allowing the adjacency to reach `Full`. However, if physical path MTU is actually smaller than large LSUs, `Loading` will still stall on fragmented or dropped packets.
- **Duplicate Router IDs:** Two routers sharing the same `router-id` on the same link—or anywhere in the same area—will repeatedly tear down `ExStart` or thrash Type 1 LSAs with incrementing sequence numbers.

### Stuck in `Loading`

The neighbor agreed on DBD headers, requested missing LSAs via LSR, and either never received the LSU or rejected it:

- **L2 MTU blackhole for large LSUs:** `Hello` and `DBD` packets are small and pass, but a 1500-byte LSU gets dropped by an intermediate switch with a lower MTU. Test with `ping -M do -s 1472 <peer-ip>` (adjusting for your target MTU).
- **Corrupt checksum or LSA overflow:** Check `show ip ospf neighbor detail` for `LSA Request list` and `Retransmission list` counts that never drain.

> [!WARNING]
> Never blindly apply `ip ospf mtu-ignore` across a fabric without testing full-sized packets (`ping -M do`). Ignoring the OSPF MTU check hides L2 MTU mismatches that later break large BGP updates, VXLAN frames, or oversized LSUs.

## Multi-NOS Triangle Lab Verification

Consider a three-router Area 0 triangle running mixed network operating systems (such as FRRouting, Arista cEOS, and Nokia SR Linux or BIRD2) over `point-to-point` links.

![Three-router lab topology](../../images/diagram-multinos-triangle.svg)

Use a consistent verification checklist across all three nodes before declaring the IGP healthy:

```bash
# FRRouting / Arista EOS: check neighbor state, dead timer, and interface type
vtysh -c "show ip ospf neighbor"
vtysh -c "show ip ospf interface eth1"

# Inspect the LSDB for Type 1 Router LSAs and check sequence/age
vtysh -c "show ip ospf database router"

# Verify that computed OSPF routes match Linux kernel FIB
vtysh -c "show ip route ospf"
ip -4 route show proto ospf
```

On BIRD2 (`birdc`), the equivalent diagnostics are:

```bash
sudo birdc show ospf neighbors
sudo birdc show ospf topology
sudo birdc show ospf state
```

> [!NOTE]
> Look at the `Dead Time` column in `show ip ospf neighbor`. With default `10s/40s` timers, `Dead Time` should hover between `30s` and `40s`. If it counts down below `25s` before resetting, `Hello` packets are dropping intermittently.

## LSDB Forensics: Route in Database, Missing from RIB

A prefix appearing in `show ip ospf database` does not guarantee it enters the routing table. When a route exists in the LSDB but not in `show ip route ospf`, check these four conditions in order:

1. **Network-Type Mismatch:** One peer is `broadcast` (advertising a Type 2 Network LSA link) while the other is `point-to-point` (advertising a Type 1 Point-to-Point link). Dijkstra's two-way check requires both sides of an edge to reference each other consistently; when they disagree, the edge is pruned.
2. **Unreachable Type 5 / Type 7 Forwarding Address:** An ASBR may set a non-zero `Forwarding Address` (FA) in an external LSA. Every receiving router must have an **intra-area or inter-area OSPF route** to that FA (not a BGP or static route, and not another external route) to install the prefix.
3. **ABR Without an Active Area 0 Adjacency:** An ABR that has lost all `Full` neighbors in Area 0 stops translating or accepting Type 3 Summary LSAs from other areas to prevent inter-area loops.
4. **Administrative Distance / Route Preference:** Another source (a static route with AD 1, eBGP with AD 20, or a connected interface) already owns the exact same prefix with a lower Administrative Distance than OSPF (AD 110).

To inspect a specific LSA in full detail on FRR:

```bash
vtysh -c "show ip ospf database router 10.255.0.2"
vtysh -c "show ip ospf database external 198.51.100.0"
```

Check `LS Age` (should never hit `3600` MaxAge unless being flushed), `LS Seq Number` (rapidly incrementing numbers indicate a flapping link or duplicate Router ID), and `Link connected to` fields to confirm symmetric adjacency edges.
