---
title: BGP Graceful Restart, Long-Lived Graceful Restart and Graceful Shutdown
---

# BGP Graceful Restart, Long-Lived Graceful Restart and Graceful Shutdown

When a BGP speaker restarts its control plane, loses its TCP session, or is taken offline for maintenance, the default BGP finite-state machine withdraws every prefix learned from that peer and tears down forwarding state immediately. In modern networks—where control-plane upgrades, container restarts (FRR, BIRD, GoBGP), and optical maintenance windows occur routinely—three distinct mechanisms prevent or minimize packet loss: **Graceful Shutdown (GSHUT, RFC 8326)** for planned maintenance, **Graceful Restart (GR, RFC 4724 / RFC 8538)** for non-stop forwarding across brief control-plane restarts, and **Long-Lived Graceful Restart (LLGR, RFC 9494)** for extended control-plane outages where stale routing state is preferable to blackholing traffic.

![BGP planned maintenance versus control-plane restart mechanisms comparing GSHUT, Graceful Restart, and LLGR](../../images/diagram-bgp-gr-llgr-gshut.svg)

## Mechanism Comparison and Design Boundaries

Choosing the wrong mechanism for a given failure or maintenance mode causes either unnecessary traffic loss or persistent routing loops. GSHUT is proactive and operates before a session drops; GR and LLGR are reactive and preserve forwarding state *after* the TCP session fails.

| Property | Graceful Shutdown (RFC 8326) | Graceful Restart (RFC 4724 / 8538) | Long-Lived GR (RFC 9494) |
| :--- | :--- | :--- | :--- |
| **Trigger** | Planned maintenance (operator-initiated) | Unplanned or planned control-plane restart | Extended control-plane loss beyond GR timer |
| **Session State** | TCP/BGP session remains UP during drain | TCP/BGP session goes DOWN | TCP/BGP session remains DOWN |
| **Data Plane Requirement** | None (traffic shifts to alternate paths) | Non-Stop Forwarding (forwarding survives) | Forwarding survives; stale routes deprioritized |
| **Key Protocol Signal** | Well-known community `65535:0` (`GRACEFUL_SHUTDOWN`) | Capability Code 64 (`Restart Time`, `R`/`F` bits) | Capability Code 71 (`Long-Lived Stale Time`) |
| **Typical Timer** | Manual drain window (seconds to minutes) | 60–120 seconds (max 4095 s) | Hours to days (max 16,777,215 s / ~194 days) |
| **Traffic Impact** | Zero packet loss if alternate path exists | Zero loss if topology is stable during restart | Zero loss for stable prefixes; risk on topology change |

> [!IMPORTANT]
> Graceful Restart and LLGR require **control-plane / data-plane separation**. On a pure software router (such as a Linux host running FRR without a persistent kernel FIB or where the container network namespace is destroyed on restart), restarting the process wipes the kernel FIB unless `preserve-forwarding-state` is supported and the kernel routes remain intact.

## Graceful Shutdown (RFC 8326)

Graceful Shutdown shifts traffic *away* from a router or link *before* any BGP session or interface is brought down. Instead of relying on timers after a failure, the draining router signals its peers to lower the preference of its routes so traffic drains cleanly onto backup paths.

### How RFC 8326 Works

1. The operator enables graceful shutdown on a specific eBGP/iBGP session or globally on the router.
2. The router re-advertises its routes with the well-known `GRACEFUL_SHUTDOWN` community (`65535:0`, hex `0xFFFF0000`) and optionally lowers `LOCAL_PREF` (e.g., to `0`) on iBGP announcements or prepends its AS path on eBGP announcements.
3. Receiving peers match `65535:0` in their inbound route-maps and set `LOCAL_PREF` to a low value (standard practice is `0`, below the default `100`).
4. BGP best-path selection converges onto alternate paths across the network while the draining session is still up, eliminating transient blackholes during withdrawal propagation.
5. Once interface counters drop to baseline (only control-plane traffic remains), the operator shuts down the BGP session or reloads the device.

> [!TIP]
> Apply the `GRACEFUL_SHUTDOWN` inbound policy on **all** peering and transit sessions proactively during initial provisioning. If your peers do not honor `65535:0` on inbound eBGP, GSHUT alone will not drain inbound traffic from them—you must combine it with AS-path prepending or more-specific/less-specific announcements if applicable.

### FRRouting Configuration for GSHUT

On FRR (version 8.x through 10.x), enable global graceful shutdown or per-neighbor graceful shutdown, and configure every router to honor incoming `65535:0` communities:

```text
router bgp 65001
 ! Honor incoming GSHUT on all peers via route-map
 neighbor 192.0.2.2 remote-as 65002
 neighbor 192.0.2.2 route-map EBGP-IN in
 !
 address-family ipv4 unicast
  neighbor 192.0.2.2 route-map EBGP-IN in
 exit-address-family
!
bgp community-list standard GSHUT-COMM permit graceful-shutdown
!
route-map EBGP-IN permit 10
 match community GSHUT-COMM
 set local-preference 0
 on-match next
!
route-map EBGP-IN permit 20
 ! Normal inbound policy continues here
```

To initiate a planned drain on the local FRR router before maintenance:

```bash
vtysh -c "configure terminal" -c "bgp graceful-shutdown"
```

Verify that routes are being tagged and `LOCAL_PREF` is lowered on the receiving side:

```bash
vtysh -c "show bgp ipv4 unicast community graceful-shutdown"
vtysh -c "show bgp ipv4 unicast 203.0.113.0/24"
```

## Graceful Restart (RFC 4724 and RFC 8538)

Graceful Restart decouples control-plane restarts from data-plane forwarding. When a BGP speaker's daemon restarts (for example, an in-service software upgrade or a supervisor switchover), its peers keep the last-known routes in their RIB and FIB as **stale** for up to the negotiated `Restart Time` instead of immediately withdrawing them.

### Capability Negotiation and Flags

During the BGP `OPEN` message exchange, both peers advertise Capability Code `64` (Graceful Restart):

- **Restart Flags (`R` bit, bit 0)**: Set to `1` when the speaker *has* restarted and is asking the peer to retain stale routes.
- **Notification (`N` bit, RFC 8538, bit 1)**: Set to `1` to indicate support for Graceful Restart even when a session terminates with a `NOTIFICATION` message (hard reset / Cease), rather than only on ungraceful TCP drops.
- **Restart Time (12 bits)**: Maximum time in seconds (0–4095) the peer should retain stale routes while waiting for the session to re-establish.
- **Per-AFI/SAFI Forwarding State (`F` bit)**: Set to `1` if the restarting speaker preserved its forwarding plane across the restart. If `F=0` when the speaker reconnects, the helper peer immediately flushes stale routes for that AFI/SAFI because the restarting router lost its FIB.

### End-of-RIB (EoR) Marker

Once the restarting router re-establishes the TCP/BGP session, it sends its full routing table and signals completion for each AFI/SAFI by sending an empty `UPDATE` message—the **End-of-RIB (EoR)** marker (a `WITHDRAWN_ROUTES` length of 0 and `TOTAL_PATH_ATTRIBUTE_LENGTH` of 0 for IPv4 unicast, or an empty `MP_UNREACH_NLRI` for other address families). Only after receiving EoR (or upon expiration of the `Stale-Path` timer) does the helper router delete any remaining stale routes that were not refreshed.

### Helper Mode vs. Restarting Mode

- **GR Helper Mode**: The peer retains stale routes when the neighbor drops. Most modern NOS platforms (FRR, Arista EOS, Cisco IOS-XR, Junos) enable helper mode by default or with a single global knob.
- **GR Restarting Mode**: The router itself advertises a non-zero `Restart Time` and `F=1` after preserving its FIB.

```text
router bgp 65001
 bgp graceful-restart
 bgp graceful-restart stalepath-time 360
 bgp graceful-restart restart-time 120
 ! Retain routes even on BGP NOTIFICATION (RFC 8538)
 bgp graceful-restart notification
```

> [!WARNING]
> If a topology change occurs *while* a router is in Graceful Restart, the helper keeps forwarding traffic toward the restarting router based on stale state, while the restarting router may have stale or incomplete next-hops. Never set `restart-time` excessively high (keep it at 60–120 seconds) unless LLGR is explicitly required.

## Long-Lived Graceful Restart (RFC 9494)

Standard Graceful Restart caps `Restart Time` at 4095 seconds (~68 minutes) and keeps stale routes at normal route-selection preference. If a route reflector, controller, or peering router loses its control plane for hours—for instance, during a failed controller upgrade or a prolonged management-plane partition—standard GR expires and blackholes the entire AS.

**Long-Lived Graceful Restart (LLGR, RFC 9494)** solves this by adding a second-stage stale timer using BGP Capability Code `71`:

1. **Stage 1 (Standard GR)**: When the session drops, routes are marked stale and retain their normal preference for the `Restart Time` (e.g., 120 seconds).
2. **Stage 2 (LLGR)**: When the GR timer expires and the session is still down, routes do *not* get flushed. Instead, they transition to `LLGR_STALE`, get tagged with the well-known community `LLGR_STALE` (`65535:6`, `0xFFFF0006`), and stay in the RIB/FIB for up to the negotiated `Long-Lived Stale Time` (24-bit integer, up to ~194 days).
3. **Strict Deprioritization**: Any route carrying `LLGR_STALE` MUST be treated as **least preferred** during BGP best-path selection—below any non-stale route, regardless of `LOCAL_PREF` or AS-path length. If a live alternate path exists, traffic shifts immediately to the live path; if no live path exists, traffic continues using the stale path rather than dropping.
4. **NO_LLGR (`65535:7`)**: Routes tagged with `NO_LLGR` are never retained in Stage 2 and are flushed immediately when the GR timer expires. Use `NO_LLGR` for volatile prefixes (such as customer anycast or DDoS mitigation routes) where stale state is dangerous.

### LLGR Configuration Example (BIRD 2.x)

BIRD 2.x provides mature support for RFC 9494 LLGR on Linux route reflectors and border routers:

```text
protocol bgp rr_client_1 {
    local as 65001;
    neighbor 198.51.100.10 as 65001;
    graceful restart aware;
    long lived graceful restart aware;

    ipv4 {
        import all;
        export all;
        graceful restart yes;
        long lived stale time 86400; # 24 hours in seconds
    };
}
```

## Failure-Mode Analysis and Operational Checklist

| Failure Scenario | What Happens Without Protection | Correct Mechanism | Residual Risk |
| :--- | :--- | :--- | :--- |
| Planned router OS upgrade | Hard session tear-down; 1–30 s micro-outage | **GSHUT (RFC 8326)** before reload | Inbound eBGP traffic if upstream ignores `65535:0` |
| BGP daemon crash on router with hardware FIB | FIB wiped or peer withdraws all routes | **Graceful Restart (RFC 4724 + 8538)** | Stale forwarding if physical links also fail during restart |
| Route Reflector pair unreachable for >1 hour | Standard GR expires; iBGP mesh loses all routes | **LLGR (RFC 9494)** on RR and clients | Stale routes persist if a prefix is genuinely withdrawn elsewhere |
| BGP daemon restarts without FIB preservation | `F=0` in OPEN; helper flushes stale routes anyway | Fix FIB preservation or use **GSHUT** | None if GSHUT is used prior to planned restart |

Before enabling GR or LLGR in production:
- Verify `F=1` in packet captures or `show bgp neighbors` after a simulated daemon restart (`systemctl restart frr`).
- Confirm `LLGR_STALE` (`65535:6`) is never leaked to eBGP peers that do not understand it—strip or honor `NO_LLGR` (`65535:7`) at AS boundaries where stale retention is undesirable.
- Test GSHUT drain convergence in a staging lab (see [Netlab BGP Lab](10-netlab-bgp-lab.md)) and measure packet loss with continuous `iperf3` or `mtr` probes.
