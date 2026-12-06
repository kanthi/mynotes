---
title: 'BGP Path Exploration and MRAI: Why Withdrawals Converge Slowly'
---

# BGP Path Exploration and MRAI: Why Withdrawals Converge Slowly

A common operational surprise in BGP is asymmetry between **announcement** convergence and **withdrawal** convergence. When a new prefix is advertised, BGP converges in roughly one network diameter. When that same prefix is **withdrawn** (or fails over to a less-preferred backup), BGP can take **tens of seconds to minutes** to converge globally—even across a small mesh of Autonomous Systems—because routers systematically explore every surviving backup path before concluding the prefix is unreachable.

This phenomenon is **BGP Path Exploration**, and the **Minimum Route Advertisement Interval (MRAI, RFC 4271)** is the rate-limiting timer that governs how fast (or slow) those exploratory updates propagate.

## First Principles: Why BGP Explores Ghost Paths

BGP is a **path-vector** protocol, not a link-state protocol. A router does not know the global AS graph; it only knows the paths its neighbors currently advertise.

Consider a simple 4-AS topology where `AS 1`, `AS 2`, and `AS 3` form a triangle, and `AS 0` originates `198.51.100.0/24` to all three:

```text
           [AS 0]  (originates 198.51.100.0/24)
          /  |   \
         /   |    \
    [AS 1]--[AS 2]--[AS 3]
```

Suppose `AS 1` prefers paths by shortest `AS_PATH` (tie-breaking on lowest neighbor AS):
- `AS 1`'s RIB-In contains three candidate paths:
  1. `[0]` (direct, **best**)
  2. `[2, 0]` (via AS 2)
  3. `[3, 0]` (via AS 3)
  (and via AS 2/3, `[2, 3, 0]`, `[3, 2, 0]` depending on timing).

Now `AS 0` withdraws `198.51.100.0/24` from `AS 1`, `AS 2`, and `AS 3` simultaneously:

1. **Step 1**: Suppose `AS 1` processes `AS 0`'s withdrawal slightly *before* `AS 2` and `AS 3` withdraw their updates to `AS 1`.
2. **Step 2**: `AS 1` still has `[2, 0]` and `[3, 0]` in its Adj-RIB-In! It immediately selects `[2, 0]` as its new best path and sends an **implicit withdrawal / replacement UPDATE** with `AS_PATH = [1, 2, 0]` to `AS 3`.
3. **Step 3**: `AS 3`, having just lost `[0]`, may temporarily select `[1, 2, 0]` or `[2, 0]` before receiving `AS 2`'s withdrawal.
4. **Step 4**: Only after every intermediate, invalid "ghost path" (`[2, 0]`, `[3, 0]`, `[1, 2, 0]`, `[3, 2, 0]`) has been tried, advertised, and subsequently withdrawn does `AS 1` finally converge to **unreachable**.

In a dense mesh of $N$ nodes, the number of explored paths before withdrawal can grow **exponentially** ($O(N!)$ in worst-case unconstrained topologies) without rate-limiting or loop-damping mechanisms.

### Runnable Simulation: Path Exploration in Python

The following script simulates asynchronous BGP message propagation across a 4-node clique when the origin withdraws a prefix, counting the exact number of `UPDATE` and `WITHDRAW` messages generated before convergence.

```python
from collections import deque

def simulate_bgp_withdrawal(mrai_steps=0):
    """
    Simulate BGP path exploration on a 4-AS clique (AS 1, 2, 3, 4) after AS 0 withdraws.
    mrai_steps=0 models zero MRAI (immediate advertisement on every best-path change).
    """
    # Initial Adj-RIB-In after AS 0 was reachable by AS 1, 2, 3
    # Each node knows direct [0] plus neighbor-advertised paths
    neighbors = {1: [2, 3], 2: [1, 3], 3: [1, 2]}
    rib_in = {
        1: {0: [0], 2: [2, 0], 3: [3, 0]},
        2: {0: [0], 1: [1, 0], 3: [3, 0]},
        3: {0: [0], 1: [1, 0], 2: [2, 0]},
    }
    best = {1: [0], 2: [0], 3: [0]}

    def pick_best(node):
        candidates = [p for p in rib_in[node].values() if p is not None and node not in p]
        if not candidates:
            return None
        return min(candidates, key=lambda p: (len(p), p[0]))

    # Event queue: (time, receiver, sender, new_path_or_None)
    # AS 0 withdraws from AS 1 at t=1, AS 2 at t=2, AS 3 at t=3 (slight jitter)
    events = deque([(1, 1, 0, None), (2, 2, 0, None), (3, 3, 0, None)])
    updates_sent = 0
    last_sent = {}  # (sender, receiver) -> last time sent

    while events:
        t, u, sender, path = events.popleft()
        rib_in[u][sender] = path
        new_best = pick_best(u)
        if new_best != best[u]:
            best[u] = new_best
            for v in neighbors[u]:
                # Respect MRAI delay if configured
                send_t = max(t + 1, last_sent.get((u, v), -999) + mrai_steps)
                last_sent[(u, v)] = send_t
                adv = [u] + new_best if new_best is not None else None
                events.append((send_t, v, u, adv))
                updates_sent += 1

    return updates_sent, best

for mrai in (0, 5):
    count, final_best = simulate_bgp_withdrawal(mrai_steps=mrai)
    print(f"MRAI={mrai}: total BGP messages={count}, final_best={final_best}")
```

## MRAI (Minimum Route Advertisement Interval)

RFC 4271 defines **MRAI** (`MinRouteAdvertisementIntervalTimer`) as the minimum time that must elapse between successive `UPDATE` advertisements (or withdrawals, depending on implementation) for the **same destination prefix** to a given peer.

- **RFC 4271 Defaults**: `30 seconds` for eBGP peers, `5 seconds` for iBGP peers (modern implementations jitter MRAI by multiplying by `[0.75, 1.0]` to prevent synchronization).
- **How MRAI Reduces Churn**: By holding outbound updates for a few seconds, a router coalesces intermediate ghost paths (`[2, 0]` $\to$ `[3, 0]` $\to$ `WITHDRAW`) into a **single** final `WITHDRAW`, cutting total BGP control-plane CPU and message volume dramatically.
- **The Cost of Large MRAI**: If MRAI is too high (e.g., 30s on every hop), a withdrawal traversing 4 AS hops can be delayed by up to $4 \times 30 = 120$ seconds!

### Modern 2025-2026 MRAI Best Practices

| Environment | Recommended MRAI | Rationale |
| :--- | :--- | :--- |
| **Data-Center eBGP Clos Fabric** | `0s` (`advertisement-interval 0`) | Symmetric, shallow (2–3 hop) Clos topologies have minimal path exploration; sub-second failover is critical |
| **iBGP Core / Route Reflectors** | `0s – 1s` | RRs should propagate withdrawals immediately; pair with BFD and BGP PIC Edge |
| **Internet eBGP Peering / Transit** | `5s – 30s` (vendor default, jittered) | Protects global DFZ routers from exponential update storms during major transit flaps |

> [!CAUTION]
> **MRAI and Explicit Withdrawals (RFC 4271 vs. Modern Implementations)**: RFC 4271 Section 9.2.1.1 technically allows *explicit withdrawals* (when a router has no remaining path) to bypass MRAI, or to be rate-limited per-peer. On **FRRouting** and **BIRD**, `advertisement-interval 0` disables MRAI entirely for fast DC convergence. On **Cisco IOS-XR** / **Juniper Junos**, check whether `advertisement-interval` applies per-prefix or per-peer-group, and never set `0` on full-table Internet eBGP peers without CPU/queue monitoring.

## Mitigating Path Exploration Beyond MRAI

Tuning MRAI is a trade-off between **churn** and **convergence time**. Modern networks eliminate path exploration at the root using three complementary mechanisms:

1. **BGP PIC (Prefix Independent Convergence) / Fast Reroute**: Pre-programs both the primary and backup next-hop in the FIB. When a link or peer fails, the data plane switches in < 50 ms *before* BGP finishes exploring paths.
2. **BGP Graceful Shutdown (`GSHUT`, well-known community `65535:0`, RFC 8326)**: Before taking a peer down for maintenance, advertise `GSHUT` to lower `LOCAL_PREF` to `0` across peers. Traffic drains cleanly onto real backup paths *before* the withdrawal occurs, eliminating ghost-path exploration (see [BGP Graceful Restart, LLGR, and Graceful Shutdown](13-bgp-graceful-restart-llgr-gshut.md)).
3. **BGP Add-Path (RFC 7911)** inside an AS: Allows Route Reflectors to send backup paths alongside the best path so PEs switch locally on `NEXT_HOP` IGP withdrawal without waiting for RR re-advertisement.

## Production Configuration: Tuning MRAI in FRRouting

```text
router bgp 65101
 bgp router-id 10.255.0.1
 ! Fast convergence for DC fabric eBGP peers
 neighbor FABRIC peer-group
 neighbor FABRIC advertisement-interval 0
 !
 ! Conservative MRAI for external Internet transit peers
 neighbor TRANSIT peer-group
 neighbor TRANSIT advertisement-interval 30
```

Verify the active timer per neighbor in FRR with:

```bash
vtysh -c "show bgp neighbors 10.1.0.2" | grep -i "minimum time"
```

```text
  Minimum time between advertisement runs is 0 seconds
```
