---
title: Fabric with FRR
---

# Fabric with FRR

**FRRouting (FRR)** is the standard open-source routing control plane on Linux, powering network operating systems (SONiC, Cumulus Linux, VyOS) as well as virtualized Containerlab/Netlab topologies. FRR runs a multi-daemon architecture where protocol daemons (`bgpd`, `ospfd`, `bfdd`, `pimd`) compute routes independently and push best paths into `zebra`, which arbitrates administrative distance and programs the Linux kernel FIB via Netlink.

Building a Clos leaf-spine fabric with FRR in production or a lab relies on **BGP Unnumbered (RFC 5549 / RFC 8950)** with **EVPN**, eliminating manual `/31` IPv4 interface addressing while delivering sub-second BFD failover and multi-tenant L2/L3 virtualization.

## FRR Daemon Architecture and Linux Kernel Integration

Before configuring a fabric node, verify which daemons are enabled in `/etc/frr/daemons`. Only enabled daemons start under `watchfrr`:

```ini
# /etc/frr/daemons (minimal leaf/spine BGP + BFD + EVPN setup)
zebra=yes
bgpd=yes
bfdd=yes
ospfd=no
pimd=no
staticd=yes
```

`zebra` acts as the sole writer to the Linux kernel routing table. When `bgpd` installs an ECMP route with 4 spine nexthops, `zebra` sends a single multipath `RTM_NEWROUTE` Netlink message to the kernel, which populates the kernel FIB (and on SONiC/Cumulus switches, `switchd` mirrors that Netlink event into ASIC hardware tables).

> [!NOTE]
> Enable `frr-reload` (`systemctl reload frr`) rather than `systemctl restart frr` when applying incremental config changes in production; `frr-reload.py` diffs the running configuration and applies deltas without tearing down established BGP sessions.

## BGP Unnumbered Leaf-Spine Underlay

In a BGP Unnumbered fabric, leaf-to-spine links carry **no static IPv4 or IPv6 addresses**. Instead:

1. Each interface enables IPv6 Router Advertisements (`ipv6 nd ra-interval 10`) so neighbors discover each other's IPv6 link-local (`fe80::/64`) addresses automatically.
2. `bgpd` establishes an eBGP session over the interface name (`neighbor eth1 interface peer-group SPINE`) using the peer's link-local IPv6 address.
3. With **RFC 8950** (`capability extended-nexthop`), IPv4 unicast prefixes (such as leaf loopbacks) are advertised over the IPv6 BGP session with an IPv6 link-local nexthop, and the Linux kernel routes IPv4 packets directly over those IPv6 nexthops.

### Spine Configuration (`spine1`)

All spines share ASN `65000`. Using `bgp listen range` or explicit `interface` peer-groups accepts any leaf without hardcoding leaf ASNs (`external` keyword):

```text
! /etc/frr/frr.conf on spine1
frr defaults datacenter
hostname spine1
log syslog informational
!
interface lo
 ip address 10.255.0.1/32
!
interface eth1
 ipv6 nd ra-interval 10
 no ipv6 nd suppress-ra
!
interface eth2
 ipv6 nd ra-interval 10
 no ipv6 nd suppress-ra
!
router bgp 65000
 bgp router-id 10.255.0.1
 bgp bestpath as-path multipath-relax
 neighbor LEAF peer-group
 neighbor LEAF remote-as external
 neighbor LEAF bfd
 neighbor LEAF capability extended-nexthop
 neighbor eth1 interface peer-group LEAF
 neighbor eth2 interface peer-group LEAF
 !
 address-family ipv4 unicast
  network 10.255.0.1/32
  maximum-paths 64
 exit-address-family
 !
 address-family l2vpn evpn
  neighbor LEAF activate
 exit-address-family
```

### Leaf Configuration (`leaf1`)

Each leaf uses a unique ASN (`65101`, `65102`, ...) and advertises its loopback plus VXLAN VTEP IP. Setting `frr defaults datacenter` automatically tunes BGP timers (`3 9`), `log-neighbor-changes`, and `bgp bestpath as-path multipath-relax`:

```text
! /etc/frr/frr.conf on leaf1
frr defaults datacenter
hostname leaf1
log syslog informational
!
interface lo
 ip address 10.255.1.1/32
!
interface eth1
 ipv6 nd ra-interval 10
 no ipv6 nd suppress-ra
!
interface eth2
 ipv6 nd ra-interval 10
 no ipv6 nd suppress-ra
!
router bgp 65101
 bgp router-id 10.255.1.1
 bgp bestpath as-path multipath-relax
 neighbor SPINE peer-group
 neighbor SPINE remote-as external
 neighbor SPINE bfd
 neighbor SPINE capability extended-nexthop
 neighbor eth1 interface peer-group SPINE
 neighbor eth2 interface peer-group SPINE
 !
 address-family ipv4 unicast
  network 10.255.1.1/32
  maximum-paths 64
 exit-address-family
 !
 address-family l2vpn evpn
  neighbor SPINE activate
  advertise-all-vni
 exit-address-family
```

> [!IMPORTANT]
> **`bgp bestpath as-path multipath-relax`** is mandatory in eBGP Clos fabrics when leaves have unique ASNs and traffic traverses multiple spines or pods. Without it, BGP only installs ECMP paths with identical AS-PATH sequences; with it, paths of equal AS-PATH *length* qualify for ECMP.

## Adding the Linux VXLAN Data Plane

On a Linux leaf node, FRR learns remote MAC/IP routes via `l2vpn evpn` and programs them into the Linux bridge FDB automatically when a VXLAN interface is attached to a VLAN-aware bridge:

```bash
# Create a VLAN-aware bridge and VXLAN VTEP bound to leaf1's loopback
sudo ip link add br100 type bridge vlan_filtering 1 stp_state 0
sudo ip link add vxlan100 type vxlan \
  id 10100 \
  dstport 4789 \
  local 10.255.1.1 \
  nolearning

sudo ip link set vxlan100 master br100 up
sudo ip link set br100 up
```

Note `nolearning` on `vxlan100`: data-plane flood-and-learn is disabled because FRR's `bgpd` + `zebra` populates remote VTEP FDB entries directly from EVPN Type-2 routes.

## Verification and Troubleshooting

Run these commands inside `vtysh` (or via `vtysh -c "..."`) to verify underlay and overlay convergence:

```bash
# 1. Verify BGP unnumbered sessions (both IPv4 Unicast and L2VPN EVPN)
vtysh -c "show bgp summary"

# 2. Verify BFD sub-second liveness sessions
vtysh -c "show bfd peers"

# 3. Verify ECMP underlay routes to remote leaf loopbacks
vtysh -c "show ip route 10.255.1.2/32"

# 4. Inspect EVPN Type-2 (MAC/IP) and Type-3 (IMET) routes
vtysh -c "show bgp l2vpn evpn"
```

### Common Failure Modes

- **BGP stuck in `Active` on unnumbered links**: `ipv6 nd suppress-ra` is still enabled (default on some distros) or `net.ipv6.conf.<iface>.disable_ipv6=1` is set in sysctl. Unnumbered BGP requires link-local IPv6 and Router Advertisements to discover the peer's link-local address.
- **IPv4 routes rejected with `Missing extended-nexthop`**: Both sides must negotiate `capability extended-nexthop`, and Linux kernel must support IPv4-via-IPv6 nexthops (supported in all modern kernels >= 5.x).
- **EVPN routes visible in BGP, missing from bridge FDB**: Verify `vxlan100` is enslaved to `br100`, `br100` is `UP`, and `advertise-all-vni` is configured under `address-family l2vpn evpn`.
