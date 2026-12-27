---
title: "Running Juniper Junos in Containerlab"
---

# Running Juniper Junos in Containerlab

Containerlab supports running Juniper Junos across two fundamentally different runtimes: **VM-wrapped appliances** packaged with `vrnetlab` (`vJunos-router`, `vJunos-switch`, `vJunosEvolved`, and `vSRX`) and **container-native images** (`cRPD` and `cJunosEvolved`). Choosing the right Junos image—and understanding how Containerlab maps `eth0`/`eth1+`, injects startup configurations, and handles boot times—saves hours of lab troubleshooting.

![Running Juniper Junos in Containerlab](../../images/diagram-junos-containerlab.svg)

## Choosing the Right Junos Kind for Your Lab

| Platform | Containerlab `kind` | Runtime | Free Lab Access | Interface Naming | Typical Boot Time | Best Use Case |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **vJunos-router** | `juniper_vjunosrouter` | KVM VM (`vrnetlab`) | Free `qcow2` (no account) | `ge-0/0/0+` (10 default, up to 96) | ~5–10 min | Full Junos routing, MPLS, EVPN, L3VPN |
| **vJunos-switch** | `juniper_vjunosswitch` | KVM VM (`vrnetlab`) | Free `qcow2` (no account) | `ge-0/0/0+` | ~15 min | EX/QFX Layer 2 switching, VLANs, EVPN-VXLAN |
| **vJunosEvolved** | `juniper_vjunosevolved` | KVM VM (`vrnetlab`) | Free `qcow2` (no account) | `et-0/0/0+` (up to 12 data ports) | ~15 min | PTX10001-36MR Junos OS Evolved labs |
| **vSRX** | `juniper_vsrx` | KVM VM (`vrnetlab`) | Evaluation `qcow2` | `ge-0/0/0+` (up to 9 data ports) | ~7 min | Stateful firewall zones, NAT, IPsec |
| **cRPD** | `juniper_crpd` | Native Container | Trial / eval license | `eth1+` (Linux interfaces) | Seconds | Fast BGP/OSPF/IS-IS control-plane scale & CI |
| **cJunosEvolved** | `juniper_cjunos` | Native Container | Juniper evaluation | Native EVO interfaces | Fast | Modern Junos Evolved container topologies |

> [!WARNING]
> **Nested Virtualization Restriction:** Because `vJunos-router` and `vJunos-switch` themselves use nested virtualization internally for their Routing Engine and Packet Forwarding Engine, Containerlab's documentation notes they **cannot be launched from inside a VM**—run them on a bare-metal Linux host with `/dev/kvm`. For cloud VMs or laptops without bare-metal KVM, use container-native `juniper_crpd` or `FRR` / `SR Linux`.

## Step 1: Build or Load the Container Image

### Option A: Package a Free `qcow2` with `vrnetlab` (`vJunos-router`, `vJunos-switch`, `vJunosEvolved`, `vSRX`)

Download the `qcow2` image from Juniper's support portal (no Juniper account is required for `vJunos-router`, `vJunos-switch`, and `vJunosEvolved`), place it in the matching `srl-labs/vrnetlab` subdirectory, and build the Docker image:

```bash
git clone https://github.com/srl-labs/vrnetlab.git ~/images/vrnetlab

# Example: vJunos-router
cp vJunos-router-*.qcow2 ~/images/vrnetlab/juniper/vjunos-router/
cd ~/images/vrnetlab/juniper/vjunos-router
make

# Verify the tagged image
docker images | grep vjunos
```

> [!TIP]
> On **AMD CPU hosts (`svm`)**, see [Building Vendor Lab Images with vrnetlab](04b-building-vendor-images-vrnetlab-iol-vjunos.md) for how to audit and apply the `start-junos.sh` AMD `svm` check locally before running `make docker-image`.

### Option B: Load Container-Native `cRPD`

For `juniper_crpd`, no `vrnetlab` conversion is needed—load the Docker tarball directly:

```bash
sudo docker load -i junos-routing-crpd-docker-24.2R1.14.tgz
docker images crpd
```

## Step 2: Understand Interface Mapping

A frequent source of miswired Containerlab topologies is the off-by-one shift between Containerlab's Linux `ethX` numbering and Junos data ports:

- **`eth0`** is always the **management interface**, transparently stitched to the Containerlab management network (so you can SSH/NETCONF to the node's Containerlab management IP).
- **`eth1`** maps to the **first data port** inside Junos—which is **`ge-0/0/0`** on `vJunos-router` / `vJunos-switch` / `vSRX` (and **`et-0/0/0`** on `vJunosEvolved`), **not** `0/0/1`!
- **`eth2`** maps to `ge-0/0/1` (or `et-0/0/1`), and so on.

In modern Containerlab topologies, you can write native Junos interface names (`ge-0/0/0`, `et-0/0/0`) directly in the `links:` section, and Containerlab translates them to `eth1`, `eth2`, etc. automatically.

> [!NOTE]
> `vJunos-router` exposes 10 data interfaces by default, but supports up to 96 data ports by adding `set chassis fpc 0 pic 0 number-of-ports 96` to your configuration.

## Step 3: Write a Containerlab Topology (`junos.clab.yml`)

Here is a two-router `vJunos-router` topology with partial startup configurations injected at boot:

```yaml
name: junos-lab

topology:
  nodes:
    r1:
      kind: juniper_vjunosrouter
      image: vrnetlab/juniper_vjunos-router:24.2R1.17
      startup-config: configs/r1.cfg
    r2:
      kind: juniper_vjunosrouter
      image: vrnetlab/juniper_vjunos-router:24.2R1.17
      startup-config: configs/r2.cfg

  links:
    - endpoints: ["r1:ge-0/0/0", "r2:ge-0/0/0"]
    - endpoints: ["r1:ge-0/0/1", "r2:ge-0/0/1"]
```

### Partial Startup Configurations

For VM-wrapped Junos nodes, Containerlab copies your `startup-config` file to `/config/startup-config.cfg` inside the node's lab directory and applies it **on top of** the base management/SSH/NETCONF configuration after boot. That means you only need to put your lab-specific `set` statements in `configs/r1.cfg`:

```text
set system host-name r1
set interfaces ge-0/0/0 unit 0 family inet address 10.0.12.1/30
set interfaces lo0 unit 0 family inet address 192.0.2.1/32
set protocols ospf area 0.0.0.0 interface ge-0/0/0.0 interface-type p2p
set protocols ospf area 0.0.0.0 interface lo0.0 passive
```

For **`juniper_crpd`**, Containerlab mounts the config at `/config/juniper.conf`, supports `containerlab save` to write back running configuration, and accepts a `license:` directive (mounted to `/config/license/safenet/junos_sfnt.lic`) when licensed features are required.

## Step 4: Deploy, Monitor Boot Progress, and Connect

Deploy the lab and watch the `vrnetlab` boot logs until Junos finishes provisioning:

```bash
sudo containerlab deploy -t junos.clab.yml

# Watch boot progress (vJunos-router ~5-10 min; vJunos-switch / vJunosEvolved ~15 min)
docker logs -f clab-junos-lab-r1
```

Once ready, connect via SSH, NETCONF, serial console, or container shell:

| Access Method | VM-Wrapped (`vJunos-*`, `vSRX`) | Container-Native (`cRPD`) |
| :--- | :--- | :--- |
| **Default Credentials** | `admin` / `admin@123` | `root` / `clab123` |
| **Junos CLI (SSH)** | `ssh admin@clab-junos-lab-r1` | `docker exec -it clab-junos-lab-r1 cli` |
| **NETCONF** | `ssh admin@clab-junos-lab-r1 -p 830 -s netconf` | `ssh root@clab-junos-lab-r1 -p 830 -s netconf` |
| **Serial Console** | `telnet clab-junos-lab-r1 5000` (`vJunos-router`) | N/A |
| **Container Bash** | `docker exec -it clab-junos-lab-r1 bash` | `docker exec -it clab-junos-lab-r1 bash` |

Verify interfaces and OSPF adjacency inside the Junos CLI:

```text
show interfaces terse | match ge-0/0
show ospf neighbor
show route protocol ospf
```

Tear down and clean up all containers, bridges, and veth pairs when finished:

```bash
sudo containerlab destroy -t junos.clab.yml --cleanup
```

## Troubleshooting Checklist

- **Node hangs during boot or CPU pegs at 100%:** Confirm `/dev/kvm` exists on a bare-metal host and check `docker logs -f <container>` for nested-virtualization or AMD `svm` errors.
- **SSH refuses connection right after `containerlab deploy`:** `containerlab deploy` returns as soon as the container starts, not when the guest Junos VM finishes booting. Monitor `docker logs -f` until `vrnetlab` reports configuration complete, or attach to the serial console on TCP port `5000`.
- **Links stay down between peers:** Confirm both ends map to `ge-0/0/0+` (or `et-0/0/0+` on Evolved) rather than `eth0`, and remember data interfaces have no IP addresses until configured.

## Related Chapters

- [Containerlab Fundamentals](03-containerlab-fundamentals.md)
- [Free Image Matrix & Resources](04-free-image-matrix.md)
- [Building Vendor Lab Images with vrnetlab: Cisco IOL and Juniper vJunos-router](04b-building-vendor-images-vrnetlab-iol-vjunos.md)
- [Cisco & Junos Quick Reference](../10-command-reference/06-cisco-junos-quickref.md)
