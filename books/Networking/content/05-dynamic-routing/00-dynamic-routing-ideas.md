---
title: 'Dynamic Routing Ideas: Distance-Vector vs Link-State'
---
# Dynamic Routing Ideas: Distance-Vector vs Link-State

Static routes work when a topology has one exit and never changes. As soon as a network has redundant paths, multiple sites, or frequent link changes, static routing fails: a dead link stays in the routing table until an operator edits every affected router by hand, and adding redundant paths risks forwarding loops.

Dynamic routing protocols solve this by having routers exchange reachability or topology state so every router converges on **loop-free shortest paths** automatically when links or nodes fail. Nearly all dynamic routing protocols fall into two algorithmic families—**Distance-Vector** and **Link-State**—plus **Path-Vector** (BGP), which extends distance-vector for inter-domain routing.

## Distance-Vector: Routing by Rumor

In a **Distance-Vector** protocol (such as RIP, or EIGRP with DUAL), a router does **not** know the full network map. It knows only:

1. Its directly connected subnets and link costs.
2. The distance vectors advertised by its immediate neighbors: *"I can reach prefix $P$ at cost $C$."*

Each router runs the **Bellman-Ford** update rule: for every prefix $P$ heard from neighbor $N$, candidate cost is $\text{cost}(\text{to } N) + C$. It picks the neighbor offering the lowest total cost and advertises its own resulting best `(prefix, cost)` vector to its neighbors.

### The Classic Failure: Count-to-Infinity

Because routers only see what neighbors claim, bad news travels slowly. Suppose `A -- B -- C` are connected in a line, and `C`'s link to `10.0.0.0/24` fails:

1. `C` marks `10.0.0.0/24` unreachable, or before its update arrives, `B` advertises *"I can reach `10.0.0.0/24` in 2 hops"* (which `B` learned from `C` moments earlier!).
2. `C` believes `B` has an alternate path and installs a route to `10.0.0.0/24` **via `B`** at cost 3.
3. `B` hears cost 3 from `C` and updates its own cost to 4, bouncing packets between `B` and `C` until the metric hits the protocol's infinity threshold (16 in RIP).

Distance-vector protocols mitigate this with **Split Horizon** (never advertise a route back out the interface you learned it from), **Poison Reverse** (advertise it back with metric $\infty$), and **DUAL** (EIGRP's diffusing computation, which queries neighbors before changing a path when no loop-free *feasible successor* exists).

### Path-Vector: How BGP Scales Distance-Vector

**BGP** (Border Gateway Protocol) is a **Path-Vector** protocol. Instead of advertising only a scalar metric, each BGP speaker attaches the full **`AS_PATH`** (every Autonomous System the route traversed). If a router sees its own ASN in `AS_PATH`, it rejects the route immediately—eliminating count-to-infinity across arbitrary internet topologies without needing a global topology map.

## Link-State: Every Router Shares the Same Map

In a **Link-State** protocol (**OSPF** and **IS-IS**), routers do **not** exchange routing tables. Instead, every router builds an identical, complete topological graph of the area:

1. **Neighbor Discovery:** Routers form adjacencies with directly connected peers using `Hello` packets.
2. **Reliable Flooding:** Each router generates a **Link-State Advertisement (LSA)** in OSPF (or **LSP** in IS-IS) listing its own router ID, attached links, and link costs, and floods it reliably to all routers in the area.
3. **Synchronized LSDB:** Every router stores all received LSAs/LSPs in its **Link-State Database (LSDB)**. When the network is stable, every router in the area has the **exact same LSDB**.
4. **Local SPF Calculation:** Each router independently runs **Dijkstra's Shortest Path First (SPF)** algorithm with itself as the root, computing a loop-free tree of shortest paths to every destination.

Because every router computes paths from the same graph using the same deterministic algorithm, there is no routing-by-rumor and no count-to-infinity. When a link fails, only the adjacent routers flood a single updated LSA/LSP, and every router recalculates its SPF tree in milliseconds.

## Comparing the Families

| Property | Distance-Vector (RIP / EIGRP) | Path-Vector (BGP) | Link-State (OSPF / IS-IS) |
| :--- | :--- | :--- | :--- |
| **Algorithm** | Bellman-Ford (or DUAL) | Policy + `AS_PATH` selection | Dijkstra (SPF) |
| **What routers exchange** | Best routes + metrics | Best prefixes + `AS_PATH` + attributes | Raw topology (links + costs) |
| **Loop prevention** | Split Horizon, Poison Reverse, DUAL | `AS_PATH` ASN check | Identical LSDB + deterministic SPF |
| **Convergence** | Slow (RIP) to fast (EIGRP DUAL) | Seconds to minutes (policy/MRAI) | Sub-second (with tuned timers / BFD) |
| **Scaling boundary** | Hop limit / query scope | Autonomous Systems + Route Reflectors | Areas (OSPF) / Levels (IS-IS) |
| **Primary role** | Legacy / simple enterprise | Internet, WAN, data-center underlay | Enterprise & SP IGPs, SR/MPLS underlay |

> [!TIP]
> Modern networks combine both families: a **Link-State IGP** (OSPF or IS-IS) provides fast, topology-aware reachability between loopbacks inside an AS, while **BGP** (Path-Vector) carries external internet prefixes, customer VRFs, and EVPN overlays on top of those loopbacks.

## From Protocol Tables to Packet Forwarding: RIB vs. FIB

A router may run OSPF, BGP, and static routes simultaneously. Each protocol maintains its own database (for example, the OSPF LSDB or BGP Adj-RIB-In), submits its best candidates to the global **RIB (Routing Information Base)**, and competes on two tie-breakers:

1. **Longest Prefix Match (LPM)** at forwarding time (`/26` always beats `/24`).
2. **Administrative Distance (AD)** / Route Preference when two protocols advertise the *exact same prefix* (for example, Connected `0` < Static `1` < eBGP `20` < OSPF `110` < iBGP `200` in standard Cisco/FRR defaults).

Only the winning routes in the RIB are installed into the **FIB (Forwarding Information Base)**—the kernel or ASIC hardware table used to forward packets at line rate.

## Demonstrating Bellman-Ford vs. Dijkstra Convergence

The following standalone Python script runs both algorithms on the same 4-node graph before and after a link failure, showing why Link-State sees the entire topology shift at once while Distance-Vector relies on iterative neighbor updates:

```python
#!/usr/bin/env python3
"""Compare Dijkstra (Link-State) and Bellman-Ford (Distance-Vector) on a link failure."""
import heapq

GRAPH = {
    "A": {"B": 1, "C": 4},
    "B": {"A": 1, "C": 2, "D": 5},
    "C": {"A": 4, "B": 2, "D": 1},
    "D": {"B": 5, "C": 1},
}

def dijkstra(graph: dict[str, dict[str, int]], src: str) -> dict[str, int]:
    dist = {node: 10**9 for node in graph}
    dist[src] = 0
    pq = [(0, src)]
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist[u]:
            continue
        for v, w in graph[u].items():
            if d + w < dist[v]:
                dist[v] = d + w
                heapq.heappush(pq, (dist[v], v))
    return dist

def bellman_ford_rounds(graph: dict[str, dict[str, int]], dst: str) -> list[dict[str, int]]:
    # Each node only tracks its distance to `dst` using neighbor advertisements
    dist = {node: (0 if node == dst else 10**9) for node in graph}
    history = [dist.copy()]
    for _ in range(len(graph) - 1):
        new_dist = dist.copy()
        for u in graph:
            if u == dst:
                continue
            new_dist[u] = min(w + dist[v] for v, w in graph[u].items())
        dist = new_dist
        history.append(dist.copy())
        if history[-1] == history[-2]:
            break
    return history

print("Link-State (Dijkstra from A):", dijkstra(GRAPH, "A"))
print("Distance-Vector rounds to D:")
for r, state in enumerate(bellman_ford_rounds(GRAPH, "D")):
    print(f"  round {r}: {state}")

# Simulate B--C link failure
failed = {u: {v: w for v, w in nbrs.items() if {u, v} != {"B", "C"}} for u, nbrs in GRAPH.items()}
print("After B-C failure (Dijkstra from A):", dijkstra(failed, "A"))
```

On a Linux router running **FRRouting (FRR)**, inspect the RIB, protocol provenance, and kernel FIB directly:

```bash
# Show which protocol installed each route into the Linux kernel FIB
ip route show

# Inside FRR vtysh: inspect RIB (with Administrative Distance / Metric) and OSPF LSDB
sudo vtysh -c "show ip route"
sudo vtysh -c "show ip ospf database"
```

## Common Failure Modes

| Failure Mode | Symptom | Root Cause | Fix |
| :--- | :--- | :--- | :--- |
| **Transient micro-loops** | Brief packet loss or TTL-exceeded spikes during link failover | Upstream router recalculates SPF slightly before/after downstream router | Deploy Loop-Free Alternates (LFA / TI-LFA) or ordered FIB updates |
| **OSPF adjacency stuck in `EXSTART`** | Neighbors see each other (`2-WAY`) but never synchronize LSDB | Interface MTU mismatch prevents large `DBD` packets from passing | Match L3 MTU on both ends (or enable `ip ospf mtu-ignore` only as a diagnostic) |
| **Redistribution routing loop** | Traffic bounces between OSPF and BGP/EIGRP domains | Mutual two-way redistribution without route tags or AD alignment | Tag redistributed routes with route-maps and filter tagged routes on re-entry |
| **LSDB bloat / SPF churn** | High router CPU during link flaps | Flapping edge interfaces inside a single massive OSPF Area 0 | Summarize at area boundaries, mark access ports passive, and tune SPF throttling |
