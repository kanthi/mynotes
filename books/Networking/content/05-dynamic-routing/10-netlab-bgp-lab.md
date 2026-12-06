---
title: A First BGP Lab with netlab
---

# A First BGP Lab with netlab

Hand-crafting `containerlab` YAML, Linux bridges, loopback IPs, and vendor-specific BGP/IGP configuration files for every router in a topology is slow and error-prone. **netlab** (by Ivan Pepelnjak) solves this by treating network topologies as **high-level intent**: you declare nodes, links, AS numbers, and routing modules (`ospf`, `isis`, `bgp`, `evpn`, `sr`) in a concise `topology.yml`, and `netlab` automatically allocates IPv4/IPv6 addressing, generates `containerlab` or `libvirt` manifests, renders vendor-native configurations (FRRouting, Arista cEOS, Nokia SR Linux, Cisco IOS-XRv), and runs automated validation tests.

## Prerequisites and Provider Selection

In 2025-2026, the fastest local lab backend for `netlab` is **Docker + containerlab** running **FRRouting (FRR)** or **Arista cEOS** / **Nokia SR Linux** containers.

```bash
# Install netlab and initialize containerlab + Docker integration
pipx install networklab
netlab install containerlab
netlab test clab
```

> [!TIP]
> **Choosing `frr` vs. `eos` / `srlinux`**: Start with `device: frr` (`quay.io/frrouting/frr`) for pure IP/BGP/IS-IS/OSPF labs—each container boots in ~1 second using < 50 MB RAM. Switch to `ceos` or `srlinux` only when testing vendor-specific EVPN, MPLS, or CLI syntax.

## Topology Design: Two-AS eBGP + iBGP + Loopback Peering

Consider a 3-router lab (`r1`, `r2` in `AS 65001` running OSPF + iBGP; `r3` in `AS 65002` peering via eBGP with `r2`):

```text
  [r1] -------- [r2] -------- [r3]
  AS 65001      AS 65001      AS 65002
  (OSPF + iBGP)               (eBGP)
```

Create a directory `bgp-first-lab/` and write `topology.yml`:

```yaml
defaults:
  device: frr

module: [ ospf, bgp ]

bgp:
  as_list:
    65001:
      members: [ r1, r2 ]
    65002:
      members: [ r3 ]

nodes:
  r1:
    id: 1
  r2:
    id: 2
  r3:
    id: 3

links:
- r1:
  r2:
- r2:
  r3:
```

Notice what is **not** in `topology.yml`:
- No `/30` or `/31` transit subnet math (`netlab` allocates `10.1.0.x/30` and `10.0.0.x/32` loopbacks deterministically from `node.id`).
- No manual OSPF `network` statements (`r1` and `r2` share AS 65001, so `netlab` enables OSPF on `r1–r2` and loopbacks, while excluding the external `r2–r3` link from OSPF).
- No manual `neighbor ... remote-as` or `update-source lo` (`netlab` builds the iBGP loopback session between `r1` and `r2` and the eBGP interface session between `r2` and `r3`).

## Launching, Inspecting, and Validating the Lab

Bring up the topology and inspect the generated configuration:

```bash
cd bgp-first-lab
netlab up
```

`netlab up` writes `clab.yml`, starts the containers, pushes Ansible-rendered FRR configs, and prints a summary of management IPs.

### Interactive Verification

Connect to `r1` and verify OSPF, iBGP, and end-to-end prefix reachability:

```bash
# Open vtysh directly on r1
netlab connect r1 --show "ip ospf neighbor"
netlab connect r1 --show "bgp ipv4 unicast summary"
netlab connect r1 --show "bgp ipv4 unicast"
```

Expected BGP table on `r1`:

```text
   Network          Next Hop            Metric LocPrf Weight Path
*> 10.0.0.1/32      0.0.0.0                  0         32768 i
*>i10.0.0.2/32      10.0.0.2                 0    100      0 i
*>i10.0.0.3/32      10.0.0.2                 0    100      0 65002 i
```

Notice `r1` sees `10.0.0.3/32` (`r3`'s loopback) with `Next Hop 10.0.0.2` (`r2`'s loopback). Because `netlab` automatically configures `next-hop-self` on `r2` for iBGP peers, `r1` resolves `10.0.0.2` via OSPF without needing the `r2–r3` transit subnet in OSPF.

### Automated Validation (`netlab validate`)

In 2025-2026 `netlab` workflows, you can embed declarative assertions directly in `topology.yml` and run `netlab validate` in CI:

```yaml
validate:
  ebgp_up:
    description: Verify eBGP session on r2 to r3 is Established
    nodes: [ r2 ]
    wait: 15
    plugin: bgp_neighbor(node='r3', state='Established')
  reachability:
    description: Ping r3 loopback from r1
    nodes: [ r1 ]
    exec: ping -c 2 -W 1 10.0.0.3
```

Run the suite and tear down cleanly:

```bash
netlab validate
netlab down --cleanup
```

## Extending the Lab: Custom Attributes and RFC 8950

`netlab` supports per-link or global attributes without breaking its automation:

- **Dual-Stack / RFC 8950**: Add `addressing: { p2p: { ipv6: True } }` and `bgp.sessions.ipv4: [ ibgp, ebgp ]` with `rfc8950` plugin, or simply add `ipv6: True` on links to test dual-stack peering.
- **Route Reflection**: Set `bgp.rr: True` on a node (e.g., `r2: { id: 2, bgp.rr: True }`) to convert an iBGP full mesh into a Route Reflector cluster automatically (see [BGP Route Reflectors](07-bgp-route-reflectors.md)).
- **Inspecting Rendered Configs**: Always check `netlab create` (without `up`) to inspect the exact FRR/EOS config files under `config/` before booting large topologies.

> [!NOTE]
> **Failure Mode: Stale `clab` Networks**: If a lab crashes or is killed manually with `docker rm -f`, `netlab down --cleanup` removes leftover Linux bridges, veth pairs, and `.netlab` state files so subsequent `netlab up` runs do not collide on management subnets.
