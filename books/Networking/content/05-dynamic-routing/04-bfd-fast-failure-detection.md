---
title: BFD — Fast Failure Detection
---

# BFD — Fast Failure Detection

Routing protocols are slow failure detectors. Default OSPF `Hello`/`Dead` timers take 40 seconds to notice a dead neighbor; default BGP timers take 90 to 180 seconds. Even aggressive protocol timers (such as 1-second OSPF hellos) tax the control-plane CPU because every hello must be parsed by the routing daemon. Worse, on modern Ethernet networks—where intermediate L2 switches, DWDM transponders, virtual switches, or media converters sit between two routers—a fiber cut or software hang on one side often leaves the local physical link `UP`, so link-down interrupts never fire.

**Bidirectional Forwarding Detection (BFD, RFC 5880)** decouples failure detection from routing protocols. It runs a lightweight, fixed-format UDP heartbeat between two endpoints so hardware or kernel data planes can detect forwarding blackholes in tens of milliseconds and notify OSPF, IS-IS, BGP, or static routes simultaneously.

## BFD Operating Modes and Ports

BFD defines distinct encapsulations and modes depending on path topology:

| Variant | RFC | UDP Dest Port | Use Case & Behavior |
| :--- | :--- | :--- | :--- |
| **Single-Hop Asynchronous** | RFC 5881 | `3784` | Direct L3 neighbors (TTL `255` GTSM check). Both peers transmit periodic BFD control packets at negotiated intervals. |
| **Echo Mode** | RFC 5880 / 5881 | `3785` | Local router sends an Echo packet addressed to *itself*; the peer loops it back in hardware forwarding without touching the peer's BFD CPU. Control packets slow down while Echo handles sub-50 ms detection. |
| **Multi-Hop BFD** | RFC 5883 | `4784` | Multi-hop paths such as iBGP loopback-to-loopback sessions or GRE/VXLAN tunnels. No TTL `255` check. |
| **Micro-BFD (per-LAG member)** | RFC 7130 | `3784` | Runs an independent BFD session over each physical member of an LACP/LAG bundle so a silent single-lane optical failure removes only the broken member. |

## Timer Negotiation and Detection Math

A BFD session does not require identical timers configured on both ends; peers dynamically negotiate the slowest common denominator using three parameters:

- **`Desired Min TX Interval`:** Fastest rate (in microseconds/milliseconds) the local system wants to send BFD packets.
- **`Required Min RX Interval`:** Fastest rate the local system is willing to receive BFD packets.
- **`Detect Multiplier`:** Number of consecutive missed packets before declaring the session `Down`.

The negotiated transmit interval between Peer A and Peer B is:

$$\text{TX}_{A \to B} = \max(\text{Desired\_Min\_TX}_A,\ \text{Required\_Min\_RX}_B)$$

The failure detection time on Peer B watching Peer A is:

$$\text{Detection Time}_B = \text{TX}_{A \to B} \times \text{Detect\_Multiplier}_A$$

For example, configuring `transmit-interval 50` ms, `receive-interval 50` ms, and `detect-multiplier 3` yields a **150 ms** worst-case failure detection window—over 250× faster than default OSPF timers.

> [!TIP]
> Apply a `detect-multiplier` of at least `3` (and `5` on virtualized or software-forwarded links). A multiplier of `1` or `2` causes false-positive BFD flaps whenever a single packet is dropped by micro-burst congestion or a brief kernel scheduling pause.

## Production Configuration Example (FRRouting)

FRRouting runs a dedicated `bfdd` daemon (`bfd=yes` in `/etc/frr/daemons`) that manages BFD sessions and pushes `Down` notifications to `ospfd`, `bgpd`, and `staticd`.

First, ensure `bfdd` is enabled in `/etc/frr/daemons`, then configure a reusable BFD profile and attach it to both OSPF and BGP in `/etc/frr/frr.conf`:

```text
bfd
 profile dc-fast
  transmit-interval 50
  receive-interval 50
  detect-multiplier 3
  no shutdown
 !
 profile wan-conservative
  transmit-interval 300
  receive-interval 300
  detect-multiplier 5
  no shutdown
!
interface eth1
 ip ospf bfd
 ip ospf bfd profile dc-fast
!
router bgp 65001
 neighbor 198.51.100.1 bfd
 neighbor 198.51.100.1 bfd profile wan-conservative
 neighbor 10.255.0.2 bfd
 neighbor 10.255.0.2 bfd check-control-plane-failure
```

Verify active BFD sessions, negotiated timers, and packet counters:

```bash
sudo vtysh -c "show bfd peers" \
           -c "show bfd peers counters"
```

On the Linux host, confirm the BFD UDP sockets and inspect control packets on the wire:

```bash
sudo ss -unap | grep -E "3784|4784"
sudo tcpdump -ni eth1 port 3784 -c 6
```

## Control-Plane vs. Hardware Offload

In merchant-silicon switches (Broadcom Tomahawk/Trident, Mellanox Spectrum, Cisco Silicon One), BFD is offloaded to an ASIC packet engine or FPGA so control-plane CPU spikes never interrupt BFD keepalives. On Linux-based software routers (FRR, BIRD2, VyOS), `bfdd` runs in user space by default:

- **Linux CPU scheduling risk:** If a user-space routing daemon or host workload spikes CPU, `bfdd` can miss its 50 ms transmit window and tear down healthy adjacencies.
- **Mitigation:** On software routers without NIC/DPU BFD offload, use conservative timers (`300 ms × 3 = 900 ms` or `150 ms × 4 = 600 ms`), pin `bfdd` to isolated CPU cores or real-time priority (`SCHED_FIFO`), and avoid 10 ms BFD intervals unless hardware offload is verified.

> [!WARNING]
> Be careful when pairing BFD with **BGP Graceful Restart (GR)**. If a peer's control plane restarts intentionally while its data plane continues forwarding, **BFD Echo Mode** stays `Up` (preserving forwarding), whereas **BFD Asynchronous Mode** in software will go `Down` when `bfdd` restarts—immediately tearing down the BGP session unless C-bit (`Control Plane Independent`) signaling is properly handled.

## Common Failure Modes

- **One-Sided BFD Configuration:** Enabling `bfd` on Router A without enabling it on Router B leaves the BFD session in `Down` state. In FRR and most NOSes, a BFD session in `Down` state that has never reached `Up` does not tear down OSPF/BGP—meaning you lose fast failover silently without realizing BFD never established. Always confirm `Status: up` in `show bfd peers`.
- **Firewall Blocking Return Ephemeral Ports:** BFD control packets use destination port `3784` (or `4784`), but the **source port** is an ephemeral port in `49152–65535`. Stateless ACLs that permit only `sport 3784` drop legitimate BFD traffic.
- **BFD Flap Storm Without Dampening:** A marginal optical transceiver with intermittent CRC errors causes BFD to flap dozens of times per second, triggering continuous BGP/OSPF churn. Pair BFD with interface carrier-delay / link-flap dampening or BFD hold-down timers.
