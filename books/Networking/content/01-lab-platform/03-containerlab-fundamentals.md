---
title: Containerlab Fundamentals
---

# Containerlab Fundamentals

Containerlab orchestrates container-based network topologies on Linux. Instead of booting heavyweight virtual machines for every router or switch, Containerlab launches each network operating system (NOS) as a container inside its own Linux network namespace (`netns`) and wires nodes together using kernel `veth` (virtual Ethernet) pairs.

Because `veth` pairs pass raw Ethernet frames directly between namespaces in kernel memory, a multi-router BGP/EVPN topology deploys in seconds and consumes a fraction of the RAM required by traditional hypervisor labs.

## How Containerlab Builds a Topology

When you run `containerlab deploy -t topo.clab.yml`, Containerlab performs four deterministic steps:

1. **Creates the management bridge (`clab` by default, `172.20.20.0/24`):** Every node receives an `eth0` management interface attached to this Docker bridge for SSH, gNMI, and API access.
2. **Starts each node container with its data-plane networking decoupled:** Containerlab disables Docker's default single-interface assumption for data-plane ports and waits for all containers to reach `running` state.
3. **Creates `veth` pairs and moves ends into node namespaces:** For each link `["r1:eth1", "r2:eth1"]`, Containerlab creates a `veth` pair on the host and moves one end into `r1`'s `netns` (renamed `eth1`) and the other into `r2`'s `netns` (renamed `eth1`).
4. **Generates `/etc/hosts` entries and inventory artifacts:** Writes SSH-ready hostnames and `topology-data.json` into `clab-<lab-name>/`.

![Three-router triangle lab topology showing r1, r2, and r3 connected by point-to-point transit links with loopbacks and optional edge hosts](../../images/diagram-lab-triangle.svg)

## Anatomy of a `.clab.yml` Topology File

The topology file defines the lab name, optional management subnet, node definitions (`kind`, `image`, `startup-config`), and point-to-point `links`.

Save the following triangle topology as `triangle.clab.yml`:

```yaml
name: tri

mgmt:
  network: clab-tri
  ipv4-subnet: 172.20.21.0/24

topology:
  nodes:
    r1:
      kind: linux
      image: quay.io/frrouting/frr:10.2.1
      binds:
        - configs/daemons:/etc/frr/daemons
        - configs/r1.conf:/etc/frr/frr.conf
    r2:
      kind: linux
      image: quay.io/frrouting/frr:10.2.1
      binds:
        - configs/daemons:/etc/frr/daemons
        - configs/r2.conf:/etc/frr/frr.conf
    r3:
      kind: linux
      image: quay.io/frrouting/frr:10.2.1
      binds:
        - configs/daemons:/etc/frr/daemons
        - configs/r3.conf:/etc/frr/frr.conf

  links:
    - endpoints: ["r1:eth1", "r2:eth1"]
    - endpoints: ["r1:eth2", "r3:eth1"]
    - endpoints: ["r2:eth2", "r3:eth2"]
```

> [!NOTE]
> Containerlab reserves `eth0` inside every container for the management network (`mgmt`). Always start data-plane `links` at `eth1` (or vendor-specific names such as `e1-1` for Nokia SR Linux or `Ethernet1` for Arista cEOS).

### Core `kind` Values

The `kind` field tells Containerlab how to boot the container, wait for NOS readiness, and inject startup configs:

| `kind` | NOS / Platform | Data-Plane Interface Naming | Typical Startup Config Mechanism |
| :--- | :--- | :--- | :--- |
| `linux` | FRR, Alpine, Debian, GoBGP | `eth1`, `eth2`, ... | `binds:` or `exec:` commands |
| `ceos` | Arista cEOS-lab | `eth1`, `eth2`, ... (`Ethernet1` in EOS CLI) | `startup-config:` mounted to `/mnt/flash/startup-config` |
| `nokia_srlinux` | Nokia SR Linux | `e1-1`, `e1-2`, ... | `startup-config:` |
| `cisco_xrd` | Cisco IOS XRd | `Gi0-0-0-0`, `Gi0-0-0-1`, ... | `startup-config:` |
| `bridge` | Host Linux bridge | Attaches multiple `veth` ends to one L2 domain | Pre-created on host via `ip link` or Netplan |
| `host` | Lab host namespace itself | Connects a container directly to a host NIC/veth | `endpoints: ["r1:eth1", "host:veth-lab"]` |

## Deploying, Executing Commands, and Destroying

Create the minimal `configs/daemons` file needed for FRR (`zebra=yes`, `ospfd=yes`, `bgpd=yes`), then deploy:

```bash
mkdir -p configs
cat <<'EOF' > configs/daemons
zebra=yes
bgpd=yes
ospfd=yes
staticd=yes
EOF
touch configs/r1.conf configs/r2.conf configs/r3.conf

# Deploy the topology (requires sudo or clab_admins group membership)
sudo containerlab deploy -t triangle.clab.yml

# Verify running containers and management IPs
sudo containerlab inspect -t triangle.clab.yml
```

Execute commands inside a node without opening an interactive shell:

```bash
# Inspect interfaces inside r1
sudo docker exec clab-tri-r1 ip -br addr

# Run an FRR vtysh command
sudo docker exec clab-tri-r1 vtysh -c "show ip interface brief"
```

Tear down the lab cleanly when finished:

```bash
# Destroy containers and veth pairs (keeps clab-tri/ directory unless --cleanup is passed)
sudo containerlab destroy -t triangle.clab.yml

# Destroy and wipe generated lab artifacts
sudo containerlab destroy -t triangle.clab.yml --cleanup
```

## Defaults, Groups, and `exec` Hooks

Repeating `image`, `kind`, and `binds` across 20 nodes clutters a topology file. Containerlab supports `defaults` (applied to all nodes) and `groups` (applied to named subsets), plus `exec` hooks that run inside the container immediately after links are wired:

```yaml
name: dc-fabric

topology:
  defaults:
    kind: linux
    image: quay.io/frrouting/frr:10.2.1
    exec:
      - sysctl -w net.ipv4.ip_forward=1

  groups:
    spines:
      labels:
        role: spine
    leaves:
      labels:
        role: leaf

  nodes:
    spine1:
      group: spines
    leaf1:
      group: leaves
    host1:
      kind: linux
      image: alpine:3.21
      exec:
        - ip addr add 10.10.1.10/24 dev eth1
        - ip route replace default via 10.10.1.1
```

> [!TIP]
> For Linux endpoint containers (`alpine:3.21`), `exec:` blocks are evaluated *after* Containerlab attaches `eth1`, so `ip addr add ... dev eth1` succeeds deterministically without race conditions. Starting in **Containerlab v0.84.0**, you can also declare IPv4/IPv6 link addresses on `linux` nodes directly in the topology file instead of relying solely on `exec:` hooks.

## Connecting Labs to External or Managed Bridges

Use `kind: bridge` when you need a shared Layer 2 broadcast domain (such as an OSPF broadcast segment or a host-connected lab network) instead of a point-to-point `veth` link. Containerlab **v0.84.0** adds **Managed Linux Bridges**, allowing Containerlab to create and manage lab bridges automatically in addition to attaching to pre-created host bridges:

```bash
# Optional: create an external Linux bridge on the host before deploying
sudo ip link add br-lan type bridge
sudo ip link set br-lan up
```

Reference `br-lan` in `.clab.yml`:

```yaml
  nodes:
    br-lan:
      kind: bridge
  links:
    - endpoints: ["r1:eth3", "br-lan:eth1"]
    - endpoints: ["r2:eth3", "br-lan:eth2"]
    - endpoints: ["r3:eth3", "br-lan:eth3"]
```

## What's New in Containerlab v0.84.0

Containerlab **v0.84.0** (released December 2026) introduces major workflow, declarative topology, and NOS support improvements:

- **Full-screen Terminal UI (`containerlab tui`):** Launch an interactive terminal UI to browse running topologies, inspect nodes, and operate labs directly from the CLI.
- **Declarative link impairments (`netem`) in topology YAML:** Define latency, jitter, and packet-loss impairments directly in your `.clab.yml` link definitions (supported across both local and Clabernetes `c9s` v0.11.0 runtimes) instead of applying them manually after deployment with `tools netem`.
- **Declarative `linux` link IPv4/IPv6 addresses:** Assign IPv4 and IPv6 addresses directly on `linux` node links in the topology definition.
- **Managed Linux Bridges:** Let Containerlab provision and manage Linux bridges automatically alongside existing host-managed bridges.
- **Interactive `containerlab exec --stdin --tty`:** Attach stdin and a pseudo-TTY directly through `containerlab exec` without dropping down to `docker exec -it`.
- **Rootless non-runtime commands:** Subcommands that do not interact with the container runtime can now run without `root`/`sudo`.
- **Expanded `inspect` and HTML graph viewer:** `containerlab inspect` adds `--containers` (per-component container rows) and displays container network namespaces; `containerlab graph` renders HTML topologies using the Containerlab topology viewer.
- **New & updated NOS kinds:**
  - New `rtbrick_bngblaster` kind for RtBrick BNG Blaster subscriber/access testing.
  - Cisco 8000 `TwoHundredGigE` (`TH`) and `EightHundredGigE` (`EH`) interface support; `cisco_iol` suppresses IPv6 RAs on management; `cisco_vios` fixes default `exec-timeout` syntax.
  - `mikrotik_chr` enables LACP, per-port speeds, veth carrier-loss propagation, and renames its management VRF to `clab-mgmt`.
  - `nokia_srlinux` applies topology credentials passwords to the `admin` user; `ipinfusion_ocnos` mounts its config directory for `startup-config`; SR-SIM tested on `26.10.R1`.
- **Security & lifecycle hygiene:** Generated certificates now use NIST-P384 with random X.509 serials and derived SKI/AKI; `tools` snapshot save is automation-safe; `destroy` clears the deployed topology baseline from state files and removes `netns` symlinks even if the topology file was deleted; quick-setup supports Fedora >41.

## Common Failure Modes

| Symptom | Cause | Fix |
| :--- | :--- | :--- |
| `endpoint "eth1" already exists` or `not found` | Conflicting link definitions or referencing `eth0` in `links:` | Start data-plane links at `eth1` (or `e1-1` on SR Linux) and ensure each endpoint appears once |
| `bridge "br-lan" not found` | External host bridge not created on host before `deploy` | Pre-create and `ip link set <br> up` on the host, or use a v0.84.0 managed Linux bridge |
| FRR container starts, but `vtysh` says daemon not running | Missing or wrong-permission `/etc/frr/daemons` bind mount | Bind `daemons` with `zebra=yes` and required protocol daemons enabled |
| `mgmt` subnet overlap error on `deploy` | Another running lab or Docker network already uses `172.20.20.0/24` | Set a unique `mgmt.network` and `mgmt.ipv4-subnet` per topology |
| Container stuck in `Created` or `Exited` | Insufficient RAM, missing `cgroups v2`, or wrong CPU arch (`amd64` vs `arm64`) | Check `docker logs clab-<name>-<node>` and host `uname -m` |
