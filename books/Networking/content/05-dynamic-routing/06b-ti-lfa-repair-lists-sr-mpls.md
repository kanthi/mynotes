---
title: 'TI-LFA over SR-MPLS: Computing Repair Lists and Label Stacks'
---

# TI-LFA over SR-MPLS: Computing Repair Lists and Label Stacks

When a link or node fails in a routed network, the Point of Local Repair (PLR) must divert traffic onto a loop-free backup path within tens of milliseconds—before the IGP finishes flooding Link-State Advertisements (LSAs) or Link-State PDUs (LSPs) and running a global Shortest Path First (SPF) recalculation. Classical Loop-Free Alternates (LFA, RFC 5286) and Remote LFA (RLFA, RFC 7490) fail to achieve 100% topology coverage because they rely on a single direct neighbor or a single-hop targeted LDP/GRE tunnel to a PQ node.

Topology-Independent Loop-Free Alternate (TI-LFA, RFC 9855 / draft-ietf-rtgwg-segment-routing-ti-lfa) eliminates coverage gaps by encoding the post-convergence path into an explicit Segment Routing MPLS (SR-MPLS) label stack. Because the repair path *is* the post-convergence shortest path, traffic does not bounce back toward the failure, and the backup path works on any symmetric or asymmetric link-state graph.

## First Principles: P-Space, Q-Space, and the Post-Convergence Path

To route around a failed resource $F$ (a link $S \to E$, a node $E$, or a Shared Risk Link Group) without causing a micro-loop, the PLR $S$ must forward packets to a node—or sequence of nodes—that can reach the destination $D$ without traversing $F$ and without looping back through $S$.

### Defining P-Space and Q-Space

For a protected resource $F$ and a specific destination $D$:

- **P-space $P(S, F)$**: The set of routers reachable from $S$ along shortest paths that do not traverse $F$. Equivalently, $R \in P(S, F)$ if $D_{opt}(S, R) < D_{opt}(S, F) + D_{opt}(F, R)$ (for link protection, replacing $F$ with the protected link $S \to E$; for strict inequality, avoiding ECMP ties across $F$).
- **Extended P-space $P'(S, F)$**: The union of $P(S, F)$ and the P-spaces of $S$'s direct neighbors $N_i$ (excluding $E$ for link protection, or $E$ and its links for node protection) that are reachable via a link not in $F$:
  $$P'(S, F) = P(S, F) \cup \bigcup_{N_i \neq E} P(N_i, F)$$
  Using extended P-space lets $S$ push a packet one hop to $N_i$ first, then rely on $N_i$'s shortest path to a node in $P(N_i, F)$.
- **Q-space $Q(D, F)$**: The set of routers that can reach $D$ along shortest paths without traversing $F$. Computed by running a **reverse SPF** rooted at $D$ (using reverse link metrics if the network is asymmetric) and pruning any path that crosses $F$.

When $P'(S, F) \cap Q(D, F) \neq \emptyset$, any node $PQ$ in the intersection is a valid single-segment repair target (as in RLFA). When the intersection is empty—common in ring, ladder, or dual-plane topologies with asymmetric metrics—a single Node-SID cannot bridge the gap.

### Why TI-LFA Follows the Post-Convergence Path

TI-LFA computes the **post-convergence SPF** $T_{post}(S, F)$ with the protected resource $F$ removed from the Link-State Database (LSDB). For each destination $D$:

1. The PLR traces the path from $S$ to $D$ in $T_{post}(S, F)$.
2. It identifies the **P-node** (the farthest node along that path in $P'(S, F)$) and the **Q-node** (the earliest node along that path in $Q(D, F)$).
3. If the P-node and Q-node coincide ($P = Q$), a single Node-SID to $PQ$ suffices (or zero labels if $P = Q$ is a direct neighbor reachable via a loop-free interface).
4. If $P$ and $Q$ are separated by one or more hops that would otherwise traverse $F$ under pre-convergence forwarding, TI-LFA inserts **Adjacency-SIDs** along the post-convergence path from $P$ to $Q$ to steer the packet across the gap.

```text
Pre-convergence topology (symmetric metrics = 10, except R2-R3 = 100):

        10          10          10
  [S] ------ [R1] ------ [R4] ------ [D]
   |          |           |
   | 10       | 100       | 10
   |          |           |
  [E] ------ [R2] ------ [R3]
        10          10

Protect link S-E for destination D (via E -> R2 -> R3 -> R4 -> D, or S -> R1 -> R4 -> D?):
Suppose S-R1 = 100, S-E = 10, E-R2 = 10, R2-R3 = 10, R3-R4 = 10, R4-D = 10, R1-R4 = 10:
- Pre-convergence from S to D: S -> E -> R2 -> R3 -> R4 -> D (cost 50).
- Post-convergence (S-E down): S -> R1 -> R4 -> D (cost 120).
- P'(S, S-E): R1 is a direct neighbor of S; from R1, R1 -> R4 -> D is already in Q(D, S-E)!
Now consider R2-R3 = 100 and S-R1 = 10, R1-R2 = 10, R2-D = 10, E-R2 = 10:
When P' and Q do not overlap, Adjacency-SIDs bridge P -> Q along T_post.
```

> [!IMPORTANT]
> Because TI-LFA locks the repair path onto the post-convergence SPF, traffic already flows on the exact path the IGP will converge to. When the IGP finally updates the FIB, there is no secondary traffic shift—reducing transient packet reordering and congestion.

## Computing the Repair Label Stack

In SR-MPLS, every node has a globally unique **Node-SID** (derived from its Prefix-SID index + Segment Routing Global Block, SRGB), and every link has a locally significant **Adjacency-SID** allocated from the Segment Routing Local Block (SRLB) or dynamic label space.

### The Four-Step Repair List Algorithm

For a given protected link $S \to E$ (or protected node $E$) and destination prefix $D$:

1. **Compute $T_{pre}$**: Run forward SPF from $S$ on the current topology. Only prefixes whose primary next-hop uses $F$ require a backup path.
2. **Compute $T_{post}$**: Remove $F$ from the topology and run forward SPF from $S$. This yields the post-convergence next-hop and full path $Path_{post}(S, D) = [v_0=S, v_1, v_2, \dots, v_k=D]$.
3. **Locate $P$-boundary and $Q$-boundary on $Path_{post}$**:
   - Walk forward from $S$ along $Path_{post}$ to find the last node $v_p \in P'(S, F)$.
   - Walk backward from $D$ along $Path_{post}$ (using reverse SPF from $D$ on $T_{pre} \setminus \{F\}$) to find the first node $v_q \in Q(D, F)$.
4. **Emit SIDs to bridge $S \to v_p \to \dots \to v_q$**:
   - If $v_p \in Q(D, F)$ (overlap):
     - If $v_p = v_1$ (the post-convergence direct neighbor is already in $Q$), the repair list is **empty** (0 extra labels); $S$ simply swaps/forwards the destination's Prefix-SID out the interface to $v_1$.
     - Otherwise, push `[Node-SID(v_p)]` and send out the interface toward $v_p$.
   - If $p < q$ (no overlap):
     - If $v_p \neq S$, push `[Node-SID(v_p)]` (unless $v_p = v_1$, in which case the outgoing interface already reaches $v_p$).
     - For each hop $i = p, p+1, \dots, q-1$, append `Adj-SID(v_i -> v_{i+1})`.
     - Finally, append the destination's original label (or swap the incoming Prefix-SID for $D$ with the Prefix-SID for $D$ as advertised by $v_q$, typically the same global index if SRGBs match).

### Runnable Python Prototype: P/Q Computation and Repair Stack

The following self-contained Python script builds a weighted directed graph, computes $P'(S, F)$, $Q(D, F)$, and $T_{post}(S, F)$, and outputs the exact SR-MPLS repair label stack for any protected link.

```python
import heapq
from collections import defaultdict

def dijkstra(graph, start, blocked_edges=None, blocked_nodes=None):
    blocked_edges = blocked_edges or set()
    blocked_nodes = blocked_nodes or set()
    dist = {start: 0}
    prev = {}
    pq = [(0, start)]
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist.get(u, float("inf")):
            continue
        for v, w in graph[u]:
            if v in blocked_nodes or (u, v) in blocked_edges:
                continue
            nd = d + w
            if nd < dist.get(v, float("inf")):
                dist[v] = nd
                prev[v] = u
                heapq.heappush(pq, (nd, v))
    return dist, prev

def reverse_graph(graph):
    rev = defaultdict(list)
    for u, nbrs in graph.items():
        for v, w in nbrs:
            rev[v].append((u, w))
    return rev

def reconstruct_path(prev, start, target):
    path = []
    cur = target
    while cur != start:
        path.append(cur)
        cur = prev.get(cur)
        if cur is None:
            return []
    path.append(start)
    return list(reversed(path))

def compute_ti_lfa_repair(graph, s, e, d):
    """Compute TI-LFA repair list for protected link (s, e) toward destination d."""
    blocked = {(s, e), (e, s)}
    rev = reverse_graph(graph)

    # 1. Post-convergence path from S to D without link (s, e)
    dist_post, prev_post = dijkstra(graph, s, blocked_edges=blocked)
    path_post = reconstruct_path(prev_post, s, d)
    if not path_post:
        return None, "No post-convergence path"

    # 2. P-space(S, s-e) and Extended P-space P'(S, s-e)
    dist_s_full, _ = dijkstra(graph, s)
    dist_s_no_f, _ = dijkstra(graph, s, blocked_edges=blocked)
    p_space = {n for n, dp in dist_s_no_f.items() if dp <= dist_s_full.get(n, float("inf")) and n != e}
    # Strict check: ensure shortest path from S to n does not use (s, e)
    p_space = set()
    for n in dist_s_full:
        if dist_s_no_f.get(n, float("inf")) == dist_s_full[n]:
            # Check if (s, e) is on any shortest path by comparing against path via e
            if dist_s_full[n] < dist_s_full.get(e, float("inf")) + dijkstra(graph, e)[0].get(n, float("inf")):
                p_space.add(n)

    ext_p_space = set(p_space)
    for nbr, _ in graph[s]:
        if nbr == e:
            continue
        d_nbr_full, _ = dijkstra(graph, nbr)
        d_nbr_no_f, _ = dijkstra(graph, nbr, blocked_edges=blocked)
        for n in d_nbr_full:
            if d_nbr_no_f.get(n, float("inf")) == d_nbr_full[n]:
                if d_nbr_full[n] < d_nbr_full.get(e, float("inf")) + dijkstra(graph, e)[0].get(n, float("inf")):
                    ext_p_space.add(n)
    ext_p_space.add(s)

    # 3. Q-space(D, s-e) via reverse SPF from D
    dist_rev_full, _ = dijkstra(rev, d)
    dist_rev_no_f, _ = dijkstra(rev, d, blocked_edges=blocked)
    q_space = {
        n for n in dist_rev_full
        if dist_rev_no_f.get(n, float("inf")) == dist_rev_full[n]
        and dist_rev_full[n] < min(
            dist_rev_full.get(s, float("inf")) + dijkstra(rev, s)[0].get(n, float("inf")),
            dist_rev_full.get(e, float("inf")) + dijkstra(rev, e)[0].get(n, float("inf")),
        )
    }
    q_space.add(d)

    # 4. Find farthest P-node and earliest Q-node on path_post
    p_idx = max(i for i, node in enumerate(path_post) if node in ext_p_space)
    q_idx = min(i for i, node in enumerate(path_post) if node in q_space)

    repair_stack = []
    if p_idx >= q_idx:
        # Overlap: PQ node exists on post-convergence path
        pq_node = path_post[q_idx]
        if q_idx > 1:
            repair_stack.append(f"Node-SID({pq_node})")
        # If q_idx == 1, direct neighbor is in Q-space: 0 repair labels needed
    else:
        if p_idx > 1:
            repair_stack.append(f"Node-SID({path_post[p_idx]})")
        for i in range(p_idx, q_idx):
            repair_stack.append(f"Adj-SID({path_post[i]}->{path_post[i+1]})")

    return path_post, repair_stack

if __name__ == "__main__":
    # Asymmetric ring requiring Adj-SID repair
    topo = {
        "S":  [("E", 10), ("R1", 10)],
        "E":  [("S", 10), ("R2", 10)],
        "R1": [("S", 10), ("R3", 100)],
        "R2": [("E", 10), ("R3", 10), ("D", 50)],
        "R3": [("R1", 100), ("R2", 10), ("D", 10)],
        "D":  [("R2", 50), ("R3", 10)],
    }
    path, stack = compute_ti_lfa_repair(topo, "S", "E", "D")
    print("Post-convergence path:", " -> ".join(path))
    print("Repair SID stack:     ", stack)
```

Running this script produces:

```text
Post-convergence path: S -> R1 -> R3 -> D
Repair SID stack:      ['Adj-SID(R1->R3)']
```

Because `R1` is a direct neighbor of `S`, `S` forwards out the `S -> R1` interface without needing `Node-SID(R1)`. However, `R1`'s pre-convergence shortest path to `D` goes `R1 -> S -> E -> R2 -> R3 -> D` (cost 50 vs. 110 via `R1 -> R3 -> D`), so `R1` is not in $Q(D, S\text{-}E)$. Pushing `Adj-SID(R1->R3)` forces `R1` to send the packet across the high-metric `R1 -> R3` link directly into $Q(D, S\text{-}E)$, where `R3` forwards natively to `D`.

## Hardware Constraints: Maximum SID Depth (MSD) and SRGB Translation

In production ASICs (Broadcom Jericho2/Jericho3, Cisco Silicon One, Juniper Trio), pushing an arbitrary number of labels in the fast path hits hardware **Maximum SID Depth (MSD)** limits—typically 3 to 6 labels for imposition/TI-LFA backup stacks, depending on whether the node is an ingress LER or a transit LSR performing swap-and-push.

### Node-SIDs vs. Adj-SIDs and Label Stack Compression

Every hop between $P$ and $Q$ that is not covered by a single Node-SID adds an `Adj-SID`. In a 2025-2026 network:
- **Node Protection** creates deeper stacks than **Link Protection** because removing node $E$ removes all of $E$'s incident links, shrinking both $P'(S, E)$ and $Q(D, E)$.
- If a computed repair list exceeds the platform's **Base MPLS Imposition MSD (BMI-MSD)** advertised via IGP/BGP-LS (RFC 8491 / RFC 8476), the router cannot install that TI-LFA backup in hardware and falls back to either link protection (instead of node protection) or un-protected post-convergence convergence.
- **SRGB Mismatches**: While best practice is a uniform SRGB (commonly `16000–23999` on Cisco IOS-XR/Arista EOS/FRR), multi-vendor migrations sometimes have heterogeneous SRGBs. When pushing `Node-SID(v_p)`, the PLR must encode the label using the **next-hop's SRGB** (`next_hop_srgb_base + node_index`), and when pushing an inner label for $D$, it must use $v_q$'s SRGB. Heterogeneous SRGBs are a frequent source of silent blackholing during TI-LFA activation.

## Production Configuration: Cisco IOS-XR, Arista EOS, and FRRouting

### IS-IS TI-LFA on Cisco IOS-XR

IOS-XR enables TI-LFA per address-family under the interface or globally, with explicit tie-breakers for node protection and SRLG disjointness:

```text
router isis CORE
 is-type level-2-only
 net 49.0001.1920.0000.0001.00
 address-family ipv4 unicast
  metric-style wide
  segment-routing mpls
 !
 interface Bundle-Ether10
  point-to-point
  address-family ipv4 unicast
   fast-reroute per-prefix
   fast-reroute per-prefix ti-lfa
   fast-reroute per-prefix tiebreaker node-protecting index 10
   fast-reroute per-prefix tiebreaker srlg-disjoint index 20
```

### IS-IS TI-LFA on FRRouting (FRR 10.x)

FRR supports SR-MPLS and TI-LFA under `router isis` with `fast-reroute ti-lfa`:

```text
router isis CORE
 net 49.0001.1920.0000.0001.00
 is-type level-2-only
 metric-style wide
 segment-routing on
 segment-routing global-block 16000 23999
 segment-routing node-msd 8
!
interface eth0
 ip router isis CORE
 isis network point-to-point
 isis fast-reroute ti-lfa
 isis fast-reroute ti-lfa node-protection
```

> [!TIP]
> Always pair TI-LFA with **BFD** (see [BFD Fast Failure Detection](04-bfd-fast-failure-detection.md)) on routed interfaces and LACP member links. TI-LFA only triggers once the PLR detects the local interface or neighbor failure; without hardware link-down signaling or aggressive BFD (e.g., 10ms × 3), sub-50ms protection is unachievable over virtualized or transport-switched links.

## Failure Modes and Verification

| Failure Mode | Symptom | Root Cause | Mitigation |
| :--- | :--- | :--- | :--- |
| **Repair stack exceeds MSD** | `show isis fast-reroute` shows `No Repair` or `Unprotected` for node-protecting backups | Deep $P \to Q$ gap in sparse ring/ladder with asymmetric metrics | Enable link-protection fallback (`tiebreaker node-protecting` instead of mandatory node protection); verify `node-msd` |
| **Micro-loop after repair** | Brief 200–500ms packet loss or TTL expiry *after* IGP converges | Upstream routers update FIBs before PLR/downstream routers during IGP convergence | Enable **Microloop Avoidance (RFC 5715 / Segment Routing Local/Remote)** with a 500–1000ms RIB-to-FIB hold timer |
| **PHP vs. Explicit-Null mismatch** | Traffic dropped at $PQ$ node or egress PE during failover | `Adj-SID` or `Node-SID` pops label prematurely when inner service label (L3VPN/EVPN) is exposed or misparsed | Use uniform PHP settings across the SR domain; verify `explicit-null` when QoS/EXP preservation is required |
| **Asymmetric metric trap** | Loops during failover despite symmetric interface costs | One-way TE metric or IGP overload bit set on a single link | Ensure `reverse_graph` uses true reverse IGP metrics; avoid `overload` on transit links without `metric` symmetry |

Verify programmed backup labels on IOS-XR with `show isis fast-reroute <prefix> detail` and in FRR with `show isis route` and `show mpls table`. Confirm that the backup next-hop in the forwarding table (FIB) carries the expected `push` label stack *before* pulling a fiber or shutting down a port in maintenance.
