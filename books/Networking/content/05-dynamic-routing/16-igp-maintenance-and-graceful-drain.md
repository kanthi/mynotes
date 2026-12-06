# IGP Maintenance and Graceful Drain

Taking a core or spine router offline without packet loss requires coordinating both the overlay ([BGP Graceful Shutdown](13-bgp-graceful-restart-llgr-gshut.md)) and the underlay Interior Gateway Protocol (OSPF or IS-IS). If you simply power off a router or shut down its interfaces, IGP neighbors wait for the dead timer (up to 40 seconds in OSPF unless [BFD](04-bfd-fast-failure-detection.md) is active) and then flood new LSAs/LSPs while traffic is still arriving at the dead node. Conversely, if you cost out the IGP *before* draining BGP, you can create transient forwarding loops or blackholes for traffic whose BGP next-hop has not yet shifted.

![Zero-loss planned maintenance sequence showing BGP GSHUT followed by IGP cost-out](../../images/diagram-igp-bgp-graceful-drain.svg)

## The Golden Order of Operations

Zero-loss planned maintenance follows a strict two-layer sequence: **drain the overlay (BGP) first, then cost out the underlay (IGP), and only then take interfaces down.**

1. **Pre-flight Health Check**: Confirm backup paths exist and have sufficient capacity to carry the diverted load without saturating links.
2. **BGP Graceful Shutdown (Overlay Drain)**: Signal `GRACEFUL_SHUTDOWN` (`65535:0`) on the router's BGP sessions so BGP speakers shift traffic to alternate BGP next-hops while the underlay IGP path to the draining router is still optimal.
3. **IGP Overload / Max-Metric (Underlay Drain)**: Set the router's IGP **overload bit** (IS-IS) or **max-metric** (OSPF) so it stops acting as a transit hop for other routers' traffic, while keeping its own stub/loopback reachability intact.
4. **Verify Traffic Drain**: Confirm interface `tx`/`rx` rates have dropped to control-plane baseline (keepalives, hellos, telemetry only).
5. **Perform Maintenance**: Reload, upgrade NOS, or replace optics.
6. **Restore in Reverse Order**: Bring links up -> wait for IGP adjacency and BGP convergence -> remove IGP overload/max-metric -> remove BGP GSHUT.

> [!CAUTION]
> **Never cost out the IGP before BGP GSHUT on a router that is an active BGP next-hop for transit traffic.** If you set OSPF max-metric first, other routers may still select the draining router as their BGP best path (especially if it is the only route or has higher `LOCAL_PREF`), forcing packets across suboptimal high-metric IGP paths or causing micro-loops while BGP and IGP converge out of sync.

## IS-IS Overload Bit (`set-overload-bit`)

In IS-IS, a router sets the **Overload (OL) bit** in its Link State Packet (LSP) header. When neighboring routers run SPF, they treat the overloaded router as a leaf node:

- **Transit traffic**: Other routers **never** route transit traffic *through* the overloaded router.
- **Directly connected / Loopback prefixes**: Other routers **can** still reach prefixes directly attached to the overloaded router (such as its loopback IP used for SSH/management or BGP peering).

### FRRouting IS-IS Maintenance Commands

```text
router isis CORE
 ! Immediate manual overload for maintenance
 set-overload-bit
 !
 ! Also recommended for unplanned reloads: keep OL bit set for 180s after boot
 ! until BGP has converged (prevents BGP blackholing on startup)
 set-overload-bit on-startup 180
```

Verify the OL bit is active in the local and neighbor LSP databases:

```bash
vtysh -c "show isis database detail" | grep -E "LSP ID|OL"
```

## OSPF Max-Metric Router-LSA (RFC 6987)

OSPF has no single-bit equivalent to the IS-IS overload bit. Instead, **RFC 6987** (OSPF Stub Router Advertisement) instructs the draining router to originate its Type-1 Router-LSA with every transit link cost set to `65535` (`0xFFFF`, `LSInfinity` for link metrics in Router-LSAs, though stub network links retain their normal cost).

- Any alternate path through the network with a total cost under `65535` wins SPF, diverting all transit traffic away from the router.
- If the draining router is the *only* path to a destination, OSPF still uses the `65535` link rather than dropping traffic completely—a critical safety net.

### FRRouting OSPF Maintenance Commands

```text
router ospf
 ! Immediate maintenance drain
 max-metric router-lsa administrative
 !
 ! Startup protection: advertise max-metric for 180s after reboot until BGP converges
 max-metric router-lsa on-startup 180
```

Verify on a neighboring OSPF router that the draining router's Router-LSA now advertises metric `65535` on its transit links:

```bash
vtysh -c "show ip ospf database router <draining-router-id>"
```

> [!TIP]
> Always configure `on-startup` (120–300 seconds) for both `set-overload-bit` (IS-IS) and `max-metric router-lsa` (OSPF) in your baseline templates. Without startup delay, a router that reboots brings up OSPF/IS-IS in 2 seconds and attracts transit traffic before its BGP daemon has finished receiving the full routing table—creating a **BGP blackhole on boot**.

## Interface-Level Drain (Single Link Maintenance)

When taking down a single link rather than an entire router, you do not want to overload the whole node. Instead, raise the IGP metric on *only* that interface before shutting it down:

```text
! On both sides of the link (to drain symmetrically!)
interface eth1
 ip ospf cost 65535
 ! Or for IS-IS:
 isis metric 16777214
```

> [!IMPORTANT]
> Raise the interface metric on **both ends** of a point-to-point link. Raising the metric on only one side drains traffic in one direction while the remote router continues sending return traffic over the link until you physically shut the port.

## Automated Drain Verification Script

Before executing a reload or port shutdown, verify zero residual data-plane traffic and clean control-plane state:

```bash
#!/usr/bin/env bash
set -euo pipefail

IFACE="${1:-eth1}"
SAMPLE_SEC=5

rx1=$(cat "/sys/class/net/${IFACE}/statistics/rx_packets")
tx1=$(cat "/sys/class/net/${IFACE}/statistics/tx_packets")
sleep "${SAMPLE_SEC}"
rx2=$(cat "/sys/class/net/${IFACE}/statistics/rx_packets")
tx2=$(cat "/sys/class/net/${IFACE}/statistics/tx_packets")

rx_pps=$(( (rx2 - rx1) / SAMPLE_SEC ))
tx_pps=$(( (tx2 - tx1) / SAMPLE_SEC ))

echo "Interface ${IFACE}: rx=${rx_pps} pps, tx=${tx_pps} pps"
if (( rx_pps > 50 || tx_pps > 50 )); then
  echo "WARNING: Traffic still above control-plane baseline; aborting shutdown." >&2
  exit 1
fi
echo "Link ${IFACE} drained to baseline; safe to proceed."
```

## Failure Modes During Graceful Drain

- **Asymmetric IGP Cost-Out**: Costing out only one side of an OSPF/IS-IS link leaves reverse-path traffic hitting the link when it is shut down, causing packet loss equal to the IGP/BFD detection time.
- **Unprotected BGP Blackhole on Restore**: Removing `set-overload-bit` or `max-metric` immediately after a reboot before BGP has received all routes and installed them in the FIB causes transient blackholing of transit packets.
- **Capacity Exhaustion on Backup Path**: Shifting 80 Gbps of traffic onto a 40 Gbps backup path during drain causes tail drops worse than a brief failover. Always check utilization telemetry on the alternate path before initiating GSHUT or IGP cost-out.
