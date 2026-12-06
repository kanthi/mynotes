---
title: 'Anycast Services: One Address, Many Servers, and Withdrawing When Sick'
---
# Anycast Services: One Address, Many Servers, and Withdrawing When Sick

**Anycast** assigns the exact same IP prefix (typically an IPv4 `/24` or IPv6 `/48`, the smallest prefixes accepted by global BGP) to multiple servers in different locations. Every site announces that prefix into BGP (or an IGP such as OSPF/IS-IS inside an enterprise). Routers forward each client's packets to whichever site has the best routing metric—usually the topologically nearest healthy node.

DNS is the canonical anycast workload (root servers, `.com` TLDs, `1.1.1.1`, `8.8.8.8`, `9.9.9.9`) because most queries are single-packet UDP exchanges that require zero shared state across sites.

## Why DNS Works on Anycast—and Where TCP Complicates It

For UDP DNS, anycast is naturally stateless: a client sends one UDP datagram to `198.51.100.53`, the nearest PoP receives it, and that PoP sends one UDP datagram back with source `198.51.100.53`.

**TCP DNS, DoT (port 853), and DoH (port 443)** introduce connection state. A TCP three-way handshake established with PoP A fails immediately with `RST` if subsequent segments land on PoP B. Mid-flow PoP shifts happen for two reasons:

1. **Per-packet ECMP hashing:** If a router hashes only on source/destination IP or splits packets round-robin across two equal-cost BGP paths pointing to different PoPs, a single TCP flow breaks. Routers must use **symmetric 5-tuple ECMP hashing** (`src IP, dst IP, proto, src port, dst port`).
2. **BGP convergence during a link flap or withdrawal:** Long-lived DoT/DoH sessions reset when routing shifts. Clients must handle `RST` by reconnecting (and DNS Cookies, RFC 7873, should either share a rolling secret across PoPs or let clients fall back cleanly).

> [!IMPORTANT]
> Never use the anycast VIP as the **source IP** for outbound recursive queries to authoritative nameservers. If PoP A sends an upstream query sourced from `198.51.100.53`, the authoritative server's reply will be routed to whichever PoP is topologically closest to that authoritative server—often PoP B, which has no matching socket state. Always source upstream queries from a **unicast** IP unique to that PoP.

## Health-Checking and Withdrawing When Sick

The most dangerous failure mode in anycast is a **blackhole PoP**: the server's network interface and BGP daemon are up, so the PoP keeps attracting regional user traffic, while the DNS daemon (`unbound`, `named`, `coredns`, `knotd`) is crashed, deadlocked, or returning `SERVFAIL` because its upstream transit is down.

An anycast node must **automatically withdraw its BGP route** when the service itself is unhealthy.

### Architecture of a Production Anycast Node

A Linux anycast DNS node separates the service IP from physical NICs and ties BGP announcement to an active application probe:

1. **Bind the anycast VIP to a dummy or loopback interface** (`lo` or `dummy0`) with `/32` (IPv4) and `/128` (IPv6) masks so the kernel accepts traffic for the VIP on any physical interface without running ARP/ND for it on transit links.
2. **Run a local BGP speaker** (`ExaBGP`, `BIRD`, or `FRR`) peering with the PoP's Top-of-Rack (ToR) routers over the PoP's unicast transit IPs.
3. **Run an active health-check script** that queries the local DNS daemon end-to-end (for example, resolving a canary record and checking `RCODE == NOERROR` and response latency), **not** just checking `systemctl is-active` or TCP port reachability.
4. **Apply hysteresis (debouncing):** Require $N$ consecutive failures (e.g., 3 failures at 2-second intervals = 6 seconds) before withdrawing the BGP route, and $M$ consecutive successes (e.g., 5–10 passes) before re-announcing. Rapidly announcing and withdrawing routes triggers BGP **Route Flap Damping (RFD)** at upstream peers, blacklisting your prefix for minutes.

```text
[Client] ---> [Internet / BGP] ---> [ToR Router]
                                         ^
                                    eBGP | (announces 198.51.100.0/24
                                         |  only while healthcheck passes)
                                    [BIRD / ExaBGP]
                                         ^
                                         | local probe (UDP + TCP canary query)
                                    [Unbound / BIND on lo: 198.51.100.53/32]
```

## Practical Verification and Health-Check Implementation

### Identifying Which Anycast PoP Answered

Public anycast DNS operators expose the responding PoP's identity via **NSID** (RFC 5001, EDNS option 3) or `CHAOS` `TXT` queries:

```bash
# Query NSID (standard EDNS0 mechanism)
dig @1.1.1.1 example.com +nsid

# Query CHAOS TXT id.server / hostname.bind (used by root servers and many operators)
dig @198.41.0.4 id.server CH TXT +short
dig @8.8.8.8 id.server CH TXT +short
```

### Configuring the Anycast VIP on Linux

```bash
# Add the anycast VIPs to a dedicated dummy interface
sudo ip link add anycast0 type dummy
sudo ip link set anycast0 up
sudo ip addr add 198.51.100.53/32 dev anycast0
sudo ip addr add 2001:db8:53::53/128 dev anycast0

# Prevent the kernel from answering ARP on transit NICs for the dummy VIP
sudo sysctl -w net.ipv4.conf.all.arp_ignore=1
sudo sysctl -w net.ipv4.conf.all.arp_announce=2
```

### Health-Check Probe with Hysteresis (ExaBGP)

ExaBGP runs a supervisor script as a child process; printing `announce route ...` or `withdraw route ...` to `stdout` updates the BGP RIB immediately:

```python
#!/usr/bin/env python3
"""Anycast DNS health-check wrapper for ExaBGP with hysteresis."""
import subprocess
import sys
import time

VIP_PREFIX_V4 = "198.51.100.0/24"
NEXT_HOP_V4 = "192.0.2.2"  # PoP node's unicast transit IP
DNS_TARGET = "198.51.100.53"
CANARY_NAME = "healthcheck.example.com"

FAIL_THRESHOLD = 3
PASS_THRESHOLD = 5
INTERVAL_SEC = 2

def probe_dns() -> bool:
    """Verify both UDP and TCP DNS return NOERROR within 1 second."""
    for proto_flag in ([], ["+tcp"]):
        cmd = ["dig", f"@{DNS_TARGET}", CANARY_NAME, "A", "+tries=1", "+time=1", *proto_flag]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or "status: NOERROR" not in res.stdout:
            return False
    return True

announced = False
fails = 0
passes = 0

while True:
    if probe_dns():
        fails = 0
        passes += 1
        if not announced and passes >= PASS_THRESHOLD:
            print(f"announce route {VIP_PREFIX_V4} next-hop {NEXT_HOP_V4}", flush=True)
            announced = True
    else:
        passes = 0
        fails += 1
        if announced and fails >= FAIL_THRESHOLD:
            print(f"withdraw route {VIP_PREFIX_V4} next-hop {NEXT_HOP_V4}", flush=True)
            announced = False
    time.sleep(INTERVAL_SEC)
```

> [!TIP]
> For faster convergence inside a single PoP (e.g., multiple servers behind an L3 switch), pair BGP with **BFD** (see [BFD: Fast Failure Detection](../05-dynamic-routing/04-bfd-fast-failure-detection.md)) or **ECMP** and use `gshut` (BGP Graceful Shutdown community `65535:0`) before planned maintenance so traffic drains cleanly before you stop the DNS daemon.

## Common Failure Modes

| Failure Mode | Symptom | Root Cause | Fix |
| :--- | :--- | :--- | :--- |
| **Blackhole PoP** | Users in one region time out while other regions work | DNS daemon crashed, but BGP daemon still announces the prefix | Tie BGP announcement to an active L7 DNS canary probe |
| **Upstream query replies lost** | Recursive resolver returns `SERVFAIL` on cache misses | Outbound queries sourced from the anycast VIP instead of the PoP's unicast IP | Bind `outgoing-interface` (Unbound) or `query-source` (BIND) to the node's unicast IP |
| **BGP route flapping** | Intermittent regional outages and peer suppression | Health check has zero hysteresis or probes an external target that times out | Add fail/pass counters (`3` down / `5` up) and probe local state or a reliable canary |
| **TCP/DoT resets mid-session** | UDP DNS works; DoT/DoH connections drop with `RST` | Per-packet ECMP hashing across PoPs or asymmetric routing | Enforce 5-tuple symmetric ECMP hashing on routers |
