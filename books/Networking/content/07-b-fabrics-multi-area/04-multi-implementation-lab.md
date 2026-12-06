---
title: Multi-Implementation Lab
---

# Multi-Implementation Lab

Running a single routing implementation in a lab hides protocol ambiguities, default-timer mismatches, and vendor-specific forwarding quirks that only surface when two stacks peer in production. A multi-implementation Clos lab—combining FRRouting (FRR), Arista cEOS, Nokia SR Linux, and Linux kernel hosts inside Containerlab—forces every BGP capability, EVPN route-type encoding, MTU assumption, and ECMP hash to interoperate across independent codebases.

## Why Single-Vendor Labs Miss Production Bugs

Protocol RFCs leave critical operational defaults and edge-case behaviors unspecified or optional. When every node in a testbed runs the same binary, both sides share identical interpretations of ambiguous fields:

- **ASN and router-ID tie-breaking**: FRR's `datacenter` profile vs. Arista EOS vs. Nokia SR Linux handle eBGP `allowas-in`, `as-override`, and `bgp bestpath as-path multipath-relax` differently by default.
- **RFC 8950 / RFC 5549 capability negotiation**: Some NOS images require explicit `extended-nexthop` activation per address family, while others negotiate it implicitly when peering over IPv6 link-local addresses.
- **EVPN Type-2 and Type-5 route attributes**: Route Distinguisher (RD) auto-derivation, MAC mobility extended communities, and symmetric IRB router-MAC (`rmac`) propagation vary across NOS control planes.
- **Control-plane vs. data-plane MTU**: Linux `veth` pairs default to 1500 bytes, whereas cEOS and SR Linux virtual forwarding planes may enforce 9216-byte or 1500-byte limits differently on VXLAN-encapsulated frames.

> [!IMPORTANT]
> Always test failover, graceful restart, and route-reflector or spine reload across at least two distinct NOS implementations before promoting a fabric design to production.

## Reference Multi-Vendor Clos Topology

A compact 2-spine, 2-leaf, 2-host fabric is sufficient to exercise multi-implementation eBGP unnumbered, EVPN-VXLAN, and ECMP hashing without exhausting workstation RAM:

| Role | Node Name | NOS / Image | ASN | Loopback0 |
| :--- | :--- | :--- | :--- | :--- |
| Spine 1 | `spine1` | Nokia SR Linux (`ghcr.io/nokia/srlinux`) | `65100` | `10.255.0.1/32` |
| Spine 2 | `spine2` | FRRouting (`quay.io/frrouting/frr:10.2.1`) | `65100` | `10.255.0.2/32` |
| Leaf 1 | `leaf1` | Arista cEOS (`ceos:4.33.1F`) | `65101` | `10.255.1.1/32` |
| Leaf 2 | `leaf2` | FRRouting (`quay.io/frrouting/frr:10.2.1`) | `65102` | `10.255.1.2/32` |
| Host 1 | `host1` | Alpine Linux (`alpine:3.21`) | — | `10.10.1.10/24` |
| Host 2 | `host2` | Alpine Linux (`alpine:3.21`) | — | `10.10.2.10/24` |

### Containerlab Topology Definition

Save the following topology as `multi-nos-clos.clab.yml`. It wires `spine1` (SR Linux) and `spine2` (FRR) to `leaf1` (cEOS) and `leaf2` (FRR), with Linux hosts attached to each leaf.

```yaml
name: multi-nos-clos
topology:
  nodes:
    spine1:
      kind: nokia_srlinux
      image: ghcr.io/nokia/srlinux:24.10.1
      startup-config: configs/spine1.cfg
    spine2:
      kind: linux
      image: quay.io/frrouting/frr:10.2.1
      binds:
        - configs/spine2-daemons:/etc/frr/daemons
        - configs/spine2-frr.conf:/etc/frr/frr.conf
    leaf1:
      kind: arista_ceos
      image: ceos:4.33.1F
      startup-config: configs/leaf1.cfg
    leaf2:
      kind: linux
      image: quay.io/frrouting/frr:10.2.1
      binds:
        - configs/leaf2-daemons:/etc/frr/daemons
        - configs/leaf2-frr.conf:/etc/frr/frr.conf
    host1:
      kind: linux
      image: alpine:3.21
      exec:
        - ip addr add 10.10.1.10/24 dev eth1
        - ip route replace default via 10.10.1.1
    host2:
      kind: linux
      image: alpine:3.21
      exec:
        - ip addr add 10.10.2.10/24 dev eth1
        - ip route replace default via 10.10.2.1

  links:
    - endpoints: ["spine1:e1-1", "leaf1:eth1"]
    - endpoints: ["spine1:e1-2", "leaf2:eth1"]
    - endpoints: ["spine2:eth1", "leaf1:eth2"]
    - endpoints: ["spine2:eth2", "leaf2:eth2"]
    - endpoints: ["leaf1:eth3", "host1:eth1"]
    - endpoints: ["leaf2:eth3", "host2:eth1"]
```

> [!NOTE]
> If you do not have an Arista cEOS image locally, substitute `quay.io/frrouting/frr:10.2.1` or `ghcr.io/srl-labs/sonic-vs` for `leaf1`. See [Clos Leaf-Spine](01-clos-leaf-spine.md) and [Fabric with FRR](03-fabric-with-frr.md) for single-implementation baselines.

## Aligned Configurations Across Implementations

Interoperability fails most often when BGP timers, multipath relaxation, or interface IPv6 link-local settings diverge across vendors.

### FRRouting (`spine2` and `leaf2`)

Enable `bgpd` and `zebra` in `configs/spine2-daemons` and `configs/leaf2-daemons`, and apply the `datacenter` BGP profile so FRR uses 3-second keepalive / 9-second hold timers and relaxes AS-path comparison for ECMP:

```text
zebra=yes
bgpd=yes
```

Configure `configs/leaf2-frr.conf` with unnumbered BGP toward both spines and a VRF/VXLAN or routed host subnet:

```text
frr defaults datacenter
hostname leaf2
!
interface lo
 ip address 10.255.1.2/32
!
interface eth3
 ip address 10.10.2.1/24
!
router bgp 65102
 bgp router-id 10.255.1.2
 bgp bestpath as-path multipath-relax
 neighbor SPINES peer-group
 neighbor SPINES remote-as external
 neighbor SPINES capability extended-nexthop
 neighbor eth1 interface peer-group SPINES
 neighbor eth2 interface peer-group SPINES
 !
 address-family ipv4 unicast
  network 10.255.1.2/32
  network 10.10.2.0/24
  maximum-paths 4
 exit-address-family
!
```

### Arista cEOS (`leaf1`)

On EOS, `service routing protocols model multi-agent` is required for modern BGP/EVPN parity, and `ip routing ipv6 interfaces` enables RFC 8950 unnumbered IPv4-over-IPv6-link-local next hops:

```text
service routing protocols model multi-agent
hostname leaf1
!
ip routing
ip routing ipv6 interfaces
!
interface Ethernet1
   no switchport
   ipv6 enable
!
interface Ethernet2
   no switchport
   ipv6 enable
!
interface Ethernet3
   no switchport
   ip address 10.10.1.1/24
!
interface Loopback0
   ip address 10.255.1.1/32
!
router bgp 65101
   router-id 10.255.1.1
   maximum-paths 4 ecmp 4
   bgp bestpath as-path multipath-relax
   neighbor SPINES peer group
   neighbor SPINES remote-as 65100
   neighbor SPINES timers 3 9
   neighbor interface Et1 peer-group SPINES
   neighbor interface Et2 peer-group SPINES
   !
   address-family ipv4
      neighbor SPINES next-hop address-family ipv6 originate
      network 10.255.1.1/32
      network 10.10.1.0/24
```

### Nokia SR Linux (`spine1`)

SR Linux uses structured JSON/CLI configuration where IPv6 router advertisements and BGP unnumbered (`bgp-unnumbered` or dynamic peer discovery on link-local interfaces) must align with the same `3/9` timers and AS-path multipath behavior:

```text
set / interface ethernet-1/1 admin-state enable
set / interface ethernet-1/1 subinterface 0 ipv6 admin-state enable
set / interface ethernet-1/1 subinterface 0 ipv6 router-advertisement router-role admin-state enable
set / interface ethernet-1/2 admin-state enable
set / interface ethernet-1/2 subinterface 0 ipv6 admin-state enable
set / interface ethernet-1/2 subinterface 0 ipv6 router-advertisement router-role admin-state enable
set / interface system0 admin-state enable
set / interface system0 subinterface 0 ipv4 admin-state enable
set / interface system0 subinterface 0 ipv4 address 10.255.0.1/32
set / network-instance default protocols bgp autonomous-system 65100
set / network-instance default protocols bgp router-id 10.255.0.1
set / network-instance default protocols bgp ebgp-default-policy import-reject-all false
set / network-instance default protocols bgp ebgp-default-policy export-reject-all false
set / network-instance default protocols bgp group LEAVES peer-as 65101
set / network-instance default protocols bgp group LEAVES timers keepalive-interval 3 hold-time 9
set / network-instance default protocols bgp group LEAVES afi-safi ipv4-unicast admin-state enable
set / network-instance default protocols bgp group LEAVES afi-safi ipv4-unicast ipv4-unicast advertise-ipv6-next-hops true
set / network-instance default protocols bgp group LEAVES afi-safi ipv4-unicast ipv4-unicast receive-ipv6-next-hops true
```

> [!WARNING]
> SR Linux enforces RFC 8212 (`ebgp-default-policy` rejects all eBGP routes without explicit policies unless `import-reject-all false` and `export-reject-all false` are set or explicit import/export policies are attached). FRR `datacenter` profile disables RFC 8212 by default, while `frr defaults traditional` enables it.

## Automated Interoperability Verification

Deploy the lab and verify control-plane convergence and data-plane ECMP across all implementations using a repeatable script:

```bash
# Deploy the multi-vendor topology
sudo containerlab deploy -t multi-nos-clos.clab.yml

# Verify BGP sessions on FRR leaf2 (one session to SR Linux, one to FRR spine2)
docker exec clab-multi-nos-clos-leaf2 vtysh -c "show bgp ipv4 unicast summary"

# Verify ECMP next-hops on leaf2 toward host1's subnet (10.10.1.0/24)
docker exec clab-multi-nos-clos-leaf2 ip route show 10.10.1.0/24

# Test end-to-end reachability between host1 and host2
docker exec clab-multi-nos-clos-host1 ping -c 5 10.10.2.10
```

Expected kernel FIB output on `leaf2` shows two ECMP paths via `eth1` (SR Linux `spine1`) and `eth2` (FRR `spine2`), each using an IPv6 link-local gateway (`via inet6 fe80::...`).

## Failure-Mode Analysis in Multi-Implementation Labs

| Failure Mode | Root Cause | Diagnostic Signal | Mitigation |
| :--- | :--- | :--- | :--- |
| BGP session stuck in `Active` or `Connect` | One NOS sends IPv6 Router Solicitations/Advertisements on a different interval or lacks `ipv6 enable` on the L3 port | `tcpdump -i eth1 icmp6` shows no RA/RS exchange; `show bgp summary` stays `Active` | Explicitly enable IPv6 link-local and RA on both ends of every fabric link |
| BGP up, but zero IPv4 routes installed | RFC 8212 default eBGP policy mismatch (`traditional` vs. `datacenter`) or missing `extended-nexthop` | `show bgp neighbors <if> advertised-routes` is empty or `received-routes` shows `Denied due to policy` | Attach explicit `route-map` / routing-policy on every eBGP group across all vendors |
| Single-path forwarding instead of ECMP | Shared spine ASN (`65100`) rejected or `as-path multipath-relax` disabled when leaf ASNs differ | `ip route show` lists only one `nexthop` despite two BGP paths in `show bgp ipv4 unicast` | Enable `multipath-relax` and `maximum-paths` on every leaf and spine |
| Asymmetric MTU blackhole on VXLAN | Linux `veth` or virtual NIC drops >1500B encapsulated frames while one NOS reports 9216B | `ping -M do -s 1472` passes, `ping -M do -s 1500` fails silently | Set interface MTU to `9216` on all Containerlab links and `1500` (or `9000` uniformly) on host/overlay interfaces |
| BFD flap during CPU spike | Control-plane BFD timers (`50ms x 3`) starve in virtualized containers under host load | `show bfd peers` flaps repeatedly during BGP table churn | Use `300ms x 3` in virtual labs; reserve `50ms x 3` for hardware-offloaded ASIC BFD |

> [!TIP]
> Capture packets directly on a Containerlab link using `sudo ip netns exec clab-multi-nos-clos-leaf2 tcpdump -ni eth1 -w /tmp/spine1-leaf2.pcap` to inspect raw BGP `OPEN` capabilities (`MP-BGP` AFI/SAFI and `Extended Next Hop Encoding` capability code 5).
