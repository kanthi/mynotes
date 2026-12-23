---
title: "Lab 71: FRR BGP Break-Fix Lab — RFC 8212 Policy Drops, Next-Hop-Self, and Scripted Rebuilds"
---

# Lab 71: FRR BGP Break-Fix Lab — RFC 8212 Policy Drops, Next-Hop-Self, and Scripted Rebuilds

A BGP peering session can show `Established`, tick its uptime counter cleanly, and still forward **zero routes**. This lab builds a self-contained four-router **FRRouting (FRR)** topology in Docker Compose—requiring no root/SUID privileges beyond standard Docker group access—then deliberately breaks three distinct layers of BGP operation so you can learn to separate policy failures, next-hop reachability failures, and session-layer outages on sight.

## Topology and Addressing

Two autonomous systems (`AS 65001` and `AS 65002`) each contain an edge router and a core router. The edge routers (`r1`, `r3`) peer over **eBGP**; each edge router peers with its core partner (`r2`, `r4`) over **iBGP**. Each core router attaches a `/32` address to a Linux `dummy0` interface so both control-plane propagation and end-to-end data-plane pings are testable.

```text
AS 65001                              AS 65002
r1 (edge) ──── iBGP ──── r2 (core, originates 10.2.2.2/32)
  │
  │ eBGP (10.13.13.0/29)
  │
r3 (edge) ──── iBGP ──── r4 (core, originates 10.4.4.4/32)

Links:  r1-r2 = 10.12.12.0/29   r1-r3 = 10.13.13.0/29   r3-r4 = 10.34.34.0/29
```

| Router | AS | Role | Link IPs | Originated Prefix |
| :--- | :--- | :--- | :--- | :--- |
| `r1` | 65001 | Edge | `10.12.12.2`, `10.13.13.2` | — |
| `r2` | 65001 | Core | `10.12.12.3` | `10.2.2.2/32` (`dummy0`) |
| `r3` | 65002 | Edge | `10.13.13.3`, `10.34.34.2` | — |
| `r4` | 65002 | Core | `10.34.34.3` | `10.4.4.4/32` (`dummy0`) |

> [!TIP]
> **Why `/29` instead of `/30` in Docker Compose?** Every Docker bridge network automatically reserves `.1` for the host bridge gateway. Assigning `.1` and `.2` inside a `/30` causes container startup to fail with `Address already in use`. Using `/29` leaves `.1` to Docker and gives the two routers `.2` and `.3`. (In Linux network namespaces or Containerlab veth pairs, `/30` or `/31` works normally.)

## Lab Files

### 1. FRR Daemons (`configs/daemons`)

Enable only `zebra` and `bgpd` across all four routers:

```ini
zebra=yes
bgpd=yes
ospfd=no
ospf6d=no
ripd=no
ripngd=no
isisd=no
pimd=no
ldpd=no
nhrpd=no
eigrpd=no
babeld=no
sharpd=no
pbrd=no
bfdd=no
fabricd=no
vrrpd=no
```

### 2. Core Router Config (`configs/r2.conf`)

`r2` originates `10.2.2.2/32` (which exists in its RIB via `dummy0`) and peers with `r1` over iBGP. `configs/r4.conf` mirrors this in `AS 65002` with router-id `10.34.34.3`, neighbor `10.34.34.2`, and `network 10.4.4.4/32`.

```text
hostname r2
log stdout
!
router bgp 65001
 bgp router-id 10.12.12.3
 neighbor 10.12.12.2 remote-as 65001
 !
 address-family ipv4 unicast
  neighbor 10.12.12.2 activate
  network 10.2.2.2/32
 exit-address-family
```

### 3. Edge Router Config (`configs/r1.conf`)

`r1` holds the three configuration lines that make the topology work—and that we will break one by one. `configs/r3.conf` mirrors `r1` for `AS 65002` (`bgp router-id 10.34.34.2`, iBGP neighbor `10.34.34.3` with `next-hop-self`, eBGP neighbor `10.13.13.2 remote-as 65001`).

```text
hostname r1
log stdout
!
route-map FROM-PEER permit 10
route-map TO-PEER permit 10
!
router bgp 65001
 bgp router-id 10.12.12.2
 neighbor 10.12.12.3 remote-as 65001
 neighbor 10.12.12.3 next-hop-self
 neighbor 10.13.13.3 remote-as 65002
 neighbor 10.13.13.3 route-map FROM-PEER in
 neighbor 10.13.13.3 route-map TO-PEER out
 !
 address-family ipv4 unicast
  neighbor 10.12.12.3 activate
  neighbor 10.13.13.3 activate
 exit-address-family
```

Pay attention to three subtleties in `r1.conf`:

1. **Explicit eBGP route-maps**: FRR enforces **RFC 8212** (`bgp ebgp-requires-policy` is on by default) and silently drops all inbound and outbound eBGP updates unless a policy is attached in each direction.
2. **`next-hop-self` toward iBGP**: By default, `r1` preserves the eBGP peer's IP (`10.13.13.3`) as the `NEXT_HOP` when reflecting routes to `r2`. Because `r2` has no route to `10.13.13.0/29`, `next-hop-self` rewrites the next hop to `10.12.12.2`.
3. **Config line ordering**: `neighbor <ip> remote-as <as>` **must** appear before any `route-map` statement for that neighbor, or FRR rejects the remainder of the configuration with `Specify remote-as or peer-group commands first`.

### 4. Docker Compose Topology (`docker-compose.yml`)

Pin a specific FRR tag in production labs if you want deterministic behavior. Note that `zebra` requires `SYS_ADMIN` in addition to `NET_ADMIN` and `NET_RAW` inside containers (`Wanted caps: cap_net_admin,cap_net_raw,cap_sys_admin=p`):

```yaml
name: bgp-break-fix
services:
  r1:
    image: frrouting/frr:latest
    container_name: bgp-r1
    hostname: r1
    cap_add: [NET_ADMIN, NET_RAW, SYS_ADMIN, NET_BIND_SERVICE]
    volumes:
      - ./configs/r1.conf:/etc/frr/frr.conf:ro
      - ./configs/daemons:/etc/frr/daemons:ro
    networks:
      net-a: { ipv4_address: 10.12.12.2 }
      net-x: { ipv4_address: 10.13.13.2 }

  r2:
    image: frrouting/frr:latest
    container_name: bgp-r2
    hostname: r2
    cap_add: [NET_ADMIN, NET_RAW, SYS_ADMIN, NET_BIND_SERVICE]
    command: ["bash", "-c", "ip link add dummy0 type dummy; ip link set dummy0 up; ip addr add 10.2.2.2/32 dev dummy0; exec /usr/lib/frr/docker-start"]
    volumes:
      - ./configs/r2.conf:/etc/frr/frr.conf:ro
      - ./configs/daemons:/etc/frr/daemons:ro
    networks:
      net-a: { ipv4_address: 10.12.12.3 }

  r3:
    image: frrouting/frr:latest
    container_name: bgp-r3
    hostname: r3
    cap_add: [NET_ADMIN, NET_RAW, SYS_ADMIN, NET_BIND_SERVICE]
    volumes:
      - ./configs/r3.conf:/etc/frr/frr.conf:ro
      - ./configs/daemons:/etc/frr/daemons:ro
    networks:
      net-x: { ipv4_address: 10.13.13.3 }
      net-b: { ipv4_address: 10.34.34.2 }

  r4:
    image: frrouting/frr:latest
    container_name: bgp-r4
    hostname: r4
    cap_add: [NET_ADMIN, NET_RAW, SYS_ADMIN, NET_BIND_SERVICE]
    command: ["bash", "-c", "ip link add dummy0 type dummy; ip link set dummy0 up; ip addr add 10.4.4.4/32 dev dummy0; exec /usr/lib/frr/docker-start"]
    volumes:
      - ./configs/r4.conf:/etc/frr/frr.conf:ro
      - ./configs/daemons:/etc/frr/daemons:ro
    networks:
      net-b: { ipv4_address: 10.34.34.3 }

networks:
  net-a:
    driver: bridge
    ipam: { config: [{ subnet: 10.12.12.0/29 }] }
  net-x:
    driver: bridge
    ipam: { config: [{ subnet: 10.13.13.0/29 }] }
  net-b:
    driver: bridge
    ipam: { config: [{ subnet: 10.34.34.0/29 }] }
```

## Deploy and Verify the Healthy Baseline

```bash
docker compose up -d
```

Within ~10 seconds, all four routers converge. Check `r2`'s BGP table and prove end-to-end forwarding:

```bash
docker exec bgp-r2 vtysh -c "show ip bgp"
docker exec bgp-r2 ping -c 3 -W 2 10.4.4.4
docker exec bgp-r4 ping -c 3 -W 2 10.2.2.2
```

On `r2`, the remote prefix should read `*>i10.4.4.4/32` with next hop `10.12.12.2` (`r1`), `LocPrf 100`, and path `65002 i`.

## Three Layered Failure Drills

### Break 1: Strip eBGP Policies (RFC 8212 Silent Drop)

Remove both route-map attachments on `r1`'s eBGP neighbor without restarting FRR:

```bash
docker exec bgp-r1 vtysh -c 'configure terminal' -c 'router bgp 65001' \
  -c 'no neighbor 10.13.13.3 route-map FROM-PEER in' \
  -c 'no neighbor 10.13.13.3 route-map TO-PEER out'
```

Inspect `show ip bgp summary` and `show ip bgp neighbors 10.13.13.3`:

```text
Neighbor        V         AS   MsgRcvd   MsgSent   TblVer  InQ OutQ  Up/Down State/PfxRcd   PfxSnt
10.13.13.3      4      65002         3         3        0    0    0 00:00:08     (Policy) (Policy)
```

The TCP session never drops and the BGP FSM remains `Established`, yet `show ip bgp neighbors` reports:

```text
Inbound updates discarded due to missing policy
Outbound updates discarded due to missing policy
0 accepted prefixes
```

**Restore**: Re-attach `FROM-PEER in` and `TO-PEER out` on `r1` and watch `10.4.4.4/32` return on `r1` and `r2`.

### Break 2: Remove `next-hop-self` on iBGP

Remove `next-hop-self` toward `r2`:

```bash
docker exec bgp-r1 vtysh -c 'configure terminal' -c 'router bgp 65001' \
  -c 'no neighbor 10.12.12.3 next-hop-self'
```

Query `r2` for `10.4.4.4/32` (`docker exec bgp-r2 vtysh -c "show ip bgp 10.4.4.4/32"`):

```text
Paths: (1 available, no best path)
  65002
    10.13.13.3 (inaccessible) from 10.12.12.2 (10.12.12.2)
      Origin IGP, localpref 100, invalid, internal
```

The prefix is still in `r2`'s BGP table, so a casual check for its presence can mislead you—but it has **no best path** because `10.13.13.3` is unreachable from `r2`, and pings to `10.4.4.4` fail silently.

**Restore**: Re-add `neighbor 10.12.12.3 next-hop-self` on `r1`; `r2` immediately resolves the next hop to `10.12.12.2` and marks the path `valid, internal, best`.

### Break 3: Administrative Neighbor Shutdown

Shut down the eBGP peer from `r3`:

```bash
docker exec bgp-r3 vtysh -c 'configure terminal' -c 'router bgp 65002' \
  -c 'neighbor 10.13.13.2 shutdown'
```

Unlike Breaks 1 and 2, the failure is loud at the session layer: `show ip bgp summary` immediately reports `Idle (Admin)` and both cross-AS prefixes vanish. Re-enable with `no neighbor 10.13.13.2 shutdown`.

## Layered Diagnostic Order

Follow this four-step triage sequence to isolate any BGP failure quickly:

1. **Session state**: `show ip bgp summary`
2. **Policy and counters**: `show ip bgp neighbors <ip>`
3. **Path validity & next hop**: `show ip bgp <prefix>`
4. **FIB & data plane**: `show ip route` and `ping`

| Symptom | First Command | Root Layer |
| :--- | :--- | :--- |
| `(Policy)` in summary, `0 accepted prefixes` | `show ip bgp neighbors <ip>` | Missing eBGP import/export policy (RFC 8212) |
| Route present, `no best path`, `(inaccessible)` | `show ip bgp <prefix>` | Next-hop reachability / missing `next-hop-self` |
| `Idle (Admin)` | `show ip bgp summary` | Local `shutdown` or session config error |
| Session Established + policies set, prefix absent | `show ip bgp` on originator | Prefix not in originator's RIB (`network` / `dummy0`) |
| BGP valid & best, `ping` drops | `show ip route` + container caps | Kernel forwarding, interface state, or missing `SYS_ADMIN` |

## Automated Cold Rebuild and Convergence Check (`rebuild.py`)

Encode your definition of "healthy" in a zero-dependency Python script that tears down the lab, restarts it, waits until all four routers hold both `/32` prefixes, and proves bidirectional data-plane reachability:

```python
#!/usr/bin/env python3
import subprocess, sys, time

ROUTERS = ["r1", "r2", "r3", "r4"]
PREFIXES = ["10.2.2.2/32", "10.4.4.4/32"]

def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, check=False)

def vtysh(router, command):
    return run(["docker", "exec", f"bgp-{router}", "vtysh", "-c", command]).stdout

def converged():
    for r in ROUTERS:
        table = vtysh(r, "show ip bgp")
        if any(p not in table for p in PREFIXES):
            return False
    return True

t0 = time.monotonic()
subprocess.run(["docker", "compose", "down", "-v"], check=True)
subprocess.run(["docker", "compose", "up", "-d"], check=True)

deadline = time.monotonic() + 60
while not converged():
    if time.monotonic() > deadline:
        sys.exit("FAIL: BGP did not converge within 60s")
    time.sleep(1)

for src, dst in [("r2", "10.4.4.4"), ("r4", "10.2.2.2")]:
    res = run(["docker", "exec", f"bgp-{src}", "ping", "-c", "3", "-W", "2", dst])
    if res.returncode != 0:
        sys.exit(f"FAIL: {src} -> {dst} ping failed")
    print(f"PASS: {src} -> {dst}")

print(f"PASS: lab converged and verified in {time.monotonic() - t0:.1f}s")
```

Clean up when finished with `docker compose down -v`.

## Follow-Up Exercises

1. Add an inbound `ip prefix-list` on `r3` denying `10.2.2.2/32`; predict every router's BGP table before applying it.
2. Add a second `/32` on `r2`'s `dummy0` and advertise it with a second `network` statement.
3. Insert a fifth router in `AS 65003` between `r1` and `r3` and trace how `AS_PATH` and `NEXT_HOP` change across two eBGP hops.

## Related Chapters

- [BGP Basics](../05-dynamic-routing/02-bgp-basics.md) — eBGP vs. iBGP mechanics and next-hop rules.
- [Policy and Filters](../05-dynamic-routing/03-policy-and-filters.md) — Prefix lists, route-maps, and RFC 8212 default-deny policies.
- [eBGP between Three Autonomous Systems](13-ebgp.md) — Multi-AS Containerlab eBGP exercise.
- [eBGP Import Policy: Exact Prefixes and More-Specifics](55-ebgp-import-policy.md) — Filtering granular prefixes on eBGP sessions.

## Additional Resources

- [Established, Empty, and Quietly Dropping Every Route (DEV Community)](https://dev.to/emaparody/established-empty-and-quietly-dropping-every-route-building-breaking-and-rebuilding-a-bgp-lab-2mlm) — Original lab walkthrough and captured run logs.
- [FRRouting BGP Documentation](https://docs.frrouting.org/en/latest/bgp.html) — Reference for `bgp ebgp-requires-policy` (RFC 8212) and `next-hop-self`.
