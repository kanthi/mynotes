---
title: netlab Modules, Provisioning and Validation
---

# netlab Modules, Provisioning and Validation

`netlab` separates network design into composable **modules** (`vlan`, `vrf`, `ospf`, `bgp`, `evpn`, `isis`, `mpls`, `sr`), **provisioning** (pushing rendered vendor configurations via Ansible), and **validation** (automated end-to-end protocol and data-plane assertions). This separation turns a lab topology into a repeatable, CI-testable specification.

## Built-In Protocol Modules

Enable modules globally with `module: [...]` or per-node by overriding `module:` on specific routers (for example, keeping `linux` hosts out of routing modules). `netlab` automatically resolves module dependencies—for example, enabling `evpn` pulls in `bgp` and `vxlan` where required.

| Module | What `netlab` Generates Automatically |
| :--- | :--- |
| **`ospf` / `ospfv3`** | Process ID, router-ID from loopback, area assignments, P2P network types, passive host interfaces |
| **`isis`** | NET/NSAP addresses derived from node ID, level-1/level-2 adjacency config, P2P links |
| **`bgp`** | Local ASN, IBGP full-mesh or route-reflector sessions, EBGP peerings across inter-AS links, loopback-to-loopback IBGP |
| **`vlan` / `vrf`** | 802.1Q subinterfaces/SVIs, L2/L3 VRF tables, route-targets (`RT`), route-distinguishers (`RD`) |
| **`vxlan` / `evpn`** | NVE/VTEP loopback bindings, L2/L3 VNIs, EVPN address-family activation across BGP peers |
| **`gateway`** | Anycast gateway / VRRP / VARP virtual MAC and IP on host-facing SVIs |

### Multi-Module EVPN Fabric Example

A 2-spine, 2-leaf VXLAN/EVPN fabric with two tenant hosts requires minimal intent:

```yaml
# evpn-fabric.yml
provider: clab
defaults.device: eos
module: [ospf, bgp, vxlan, evpn, vrf, vlan]

bgp.as: 65000

vrfs:
  tenant_a:
    evpn.transit_vni: 100100

vlans:
  red:
    vrf: tenant_a
    evpn.vni: 10010
  blue:
    vrf: tenant_a
    evpn.vni: 10020

nodes:
  spine1:
    bgp.rr: true
    module: [ospf, bgp, evpn]
  leaf1:
  leaf2:
  h1:
    device: linux
  h2:
    device: linux

links:
  - spine1-leaf1
  - spine1-leaf2
  - h1:
    leaf1:
    vlan.access: red
  - h2:
    leaf2:
    vlan.access: blue
```

`netlab` derives the underlay OSPF point-to-point links, configures `spine1` as an EVPN route reflector, builds IBGP EVPN sessions from `leaf1` and `leaf2` to `spine1`, assigns RDs/RTs for `tenant_a`, maps `red` and `blue` to VNIs `10010`/`10020`, and configures `h1` and `h2` with matching default gateways.

## Provisioning Pipeline (`netlab initial` and Custom Configs)

`netlab up` runs `netlab initial` automatically, but you can re-run provisioning independently whenever you tweak module parameters or add custom Jinja2 templates:

```bash
# Re-render and push only the BGP configuration module
netlab initial -m bgp

# Limit provisioning to a single node
netlab initial -l leaf1

# Inspect rendered configs without pushing them
ls -la node_files/
```

### Extending `netlab` with Custom Jinja2 Templates

Built-in modules intentionally cover standard protocol baselines. For features outside built-in modules (custom route-maps, QoS policies, ACLs, or telemetry exporters), attach a `config:` list to nodes or groups:

```yaml
nodes:
  leaf1:
    config: [extra-telemetry.j2]
```

`netlab` passes the full expanded topology dictionary (`interfaces`, `bgp`, `vrfs`, `nodes`) into your `.j2` template and applies it right after the base module configuration.

## Automated Validation (`netlab validate`)

`netlab validate` runs declarative assertions against the live lab—checking BGP session states, OSPF adjacencies, routing table prefixes, and end-to-end `ping` reachability—and exits non-zero on failure, making it ideal for CI pipelines.

Add a `validate:` block directly to `topology.yml`:

```yaml
validate:
  ospf_up:
    description: Verify OSPF adjacencies on leaf1
    nodes: [leaf1]
    wait: 15
    plugin: ospf_neighbor(nodes=['spine1'])
  evpn_ping:
    description: Verify inter-VLAN L3VNI reachability from h1 to h2
    nodes: [h1]
    wait: 20
    exec: ping -c 3 -W 2 h2
```

Run validation on a deployed lab:

```bash
# Execute all validation tests and print pass/fail summary
netlab validate

# Run a single test with verbose output
netlab validate --test evpn_ping -v
```

> [!TIP]
> Use `wait:` on protocol and ping checks. Even after `netlab initial` finishes pushing configs, BGP/EVPN route exchange and Linux ARP resolution can take 5–20 seconds to converge.

## Re-Running Only What Changed

| Command | Effect |
| :--- | :--- |
| `netlab create` | Recompiles `topology.yml` into `clab.yml`, `hosts.yml`, and `netlab.snapshot.yml` |
| `netlab initial` | Pushes initial + module + custom configs to already-running nodes |
| `netlab validate` | Runs `validate:` assertions without modifying device state |
| `netlab collect` | Pulls current running configs from all nodes into local files |

## Common Failure Modes

| Symptom | Cause | Fix |
| :--- | :--- | :--- |
| `Module X not supported on device Y` | Chosen NOS lacks `netlab` template support for that module | Check `netlab show modules -d <device>` before selecting NOS images |
| `netlab initial` fails on a custom `.j2` template | Vendor CLI syntax error or missing Ansible collection | Run `netlab initial -l <node> -v` to see the exact failing CLI line |
| `netlab validate` passes locally but flakes in CI | Insufficient `wait:` timer for NOS control-plane convergence | Add `wait: 20` (or `wait_msg` retry) to protocol and ping tests |
| `netlab up` ignores edits to `evpn-fabric.yml` | Existing `netlab.snapshot.yml` from a previous run | Run `netlab down --cleanup` before re-deploying modified topology |
