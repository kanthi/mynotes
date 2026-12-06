---
title: Netlab Fundamentals
---

# Netlab Fundamentals

Containerlab excels at wiring containers and `veth` pairs, but it leaves IP addressing, loopback allocation, IGP/BGP peering, and vendor-specific CLI syntax entirely to you. When building a 12-router multi-vendor EVPN or MPLS lab, hand-writing 12 startup configs is slow and error-prone.

`netlab` sits above Containerlab as an intent-driven topology compiler. You describe *what* the network should do in a concise `topology.yml`—nodes, links, VLANs, OSPF areas, BGP ASNs—and `netlab` allocates IPs, renders vendor-neutral Jinja2 templates into NOS-specific configs, generates `clab.yml`, and invokes Containerlab to boot the fabric.

![Dual-engine lab architecture showing Netlab compiling YAML intent into vendor configs at Layer 1, delegating orchestration to Containerlab at Layer 2, and running NOS containers over veth pairs at Layer 3](../../images/diagram-netlab-stack.svg)

## Intent vs. Plumbing: What `netlab` Automates

| Task | Raw Containerlab | `netlab` + Containerlab (`provider: clab`) |
| :--- | :--- | :--- |
| **Loopback & transit IPAM** | Manual IP assignment in every config file | Automatic allocation from configurable pools (`10.0.0.x/32`, `10.1.0.x/30`) |
| **Vendor CLI syntax** | Write FRR `vtysh`, EOS, or SR Linux configs by hand | One YAML declaration (`ospf:`, `bgp:`) compiles to any supported NOS |
| **Ansible inventory** | Built manually or parsed from `topology-data.json` | Auto-generated `hosts.yml` and `group_vars/` ready for playbooks |
| **Multi-vendor swaps** | Rewrite every config file when swapping FRR for cEOS | Change `device: eos` on one node; `netlab` re-renders configs |
| **Container & `veth` wiring** | Defined in `.clab.yml` | Generated automatically in `clab.yml` and deployed via `containerlab` |

## Minimal `netlab` Topology

A three-node multi-vendor OSPF + IBGP lab in `netlab` requires ~25 lines of YAML. Save this as `topology.yml` in an empty directory:

```yaml
# topology.yml
provider: clab
defaults.device: frr

module: [ospf, bgp]

bgp.as: 65100

nodes:
  r1:
  r2:
  r3:
    device: linux

links:
  - r1-r2
  - r1-r3
  - r2-r3
```

In this topology:
- `r1` and `r2` run FRRouting (`defaults.device: frr`) with OSPF area `0.0.0.0` and an IBGP full mesh in AS `65100`.
- `r3` is a Linux endpoint (`device: linux`) that receives IP addressing and static/default routing without running BGP.
- Every link automatically receives a unique IPv4 `/30` (or `/31` if configured) from `netlab`'s default `p2p` address pool, and every router receives a `/32` loopback IP.

## The `netlab` Workflow: `up`, `status`, `connect`, `down`

Run `netlab up` in the directory containing `topology.yml`:

```bash
# Compile topology, render configs, deploy Containerlab, and provision nodes
netlab up
```

Behind the scenes, `netlab up` executes four stages:
1. **`netlab create`:** Resolves IPAM, builds the expanded data model (`netlab.snapshot.yml`), writes `clab.yml`, and generates Ansible inventory (`hosts.yml`).
2. **Containerlab deploy:** Runs `containerlab deploy -t clab.yml` to launch containers and wire `veth` pairs.
3. **`netlab initial`:** Runs Ansible to push initial interface, loopback, OSPF, and BGP configurations to every node.
4. **Readiness check:** Verifies management SSH/API reachability and reports completion.

Once deployed, inspect the lab and connect directly to any node without looking up IPs:

```bash
# Show running nodes, management IPs, and provider status
netlab status

# Open an interactive shell / CLI on r1
netlab connect r1

# Execute a single command on r2 without entering an interactive shell
netlab connect r2 -- vtysh -c "show ip bgp summary"

# Tear down Containerlab containers and clean up generated artifacts
netlab down --cleanup
```

> [!TIP]
> Use `netlab create` without `netlab up` when you only want to inspect the generated `clab.yml`, `hosts.yml`, and `node_files/` before deploying any containers.

## Mixed-Provider Labs (`clab` + `libvirt`)

While Containerlab handles container-native NOS images (`frr`, `eos` via cEOS, `srlinux`, `xrd`), some platforms—such as Juniper vPTX/vSRX or Cisco IOSv—only exist as KVM virtual machines. `netlab` supports mixing providers in a single topology by setting `provider: libvirt` globally and overriding `provider: clab` on individual nodes (or vice versa), bridging the two worlds automatically via Linux bridges.

```yaml
provider: libvirt

nodes:
  core1:
    device: iosv          # Boots as KVM VM via libvirt
  edge1:
    device: frr
    provider: clab        # Boots as Containerlab container
  edge2:
    device: eos
    provider: clab
```

## Customizing Addressing Pools and Link Attributes

Override default IPv4/IPv6 pools or link properties directly in `topology.yml`:

```yaml
addressing:
  loopback:
    ipv4: 10.255.0.0/24
    ipv6: 2001:db8:ffff::/48
  p2p:
    ipv4: 10.10.0.0/16
    ipv6: 2001:db8:10::/48

links:
  - r1:
    r2:
    mtu: 9000
    ospf.cost: 50
    bandwidth: 10000
```

Adding an IPv6 prefix to `addressing` automatically enables dual-stack addressing across loopbacks, P2P links, OSPFv3, and MP-BGP IPv6 unicast where supported by the chosen `device`.

## Common Failure Modes

| Symptom | Cause | Fix |
| :--- | :--- | :--- |
| `netlab up` fails on `docker` / `containerlab` permissions | User is not in `docker` or `clab_admins` group, or `sudo` is missing | Run `sudo usermod -aG docker,clab_admins $USER` and re-login |
| `Unknown device` or missing image error | `device:` name doesn't match `netlab` device table or image isn't pulled/imported | Run `netlab show devices` and `netlab show images` to verify valid names and tags |
| `netlab initial` fails with Ansible SSH timeout | Management IP unreachable or NOS still booting | Increase `netlab` boot delay or verify `clab-mgmt` bridge routing |
| Stale `clab.yml` or `netlab.snapshot.yml` conflicts with edited `topology.yml` | Previous lab artifacts remain in the directory | Run `netlab down --cleanup` before modifying and re-deploying `topology.yml` |
