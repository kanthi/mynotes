---
title: First-Hop Redundancy
---

# First-Hop Redundancy

End hosts rarely participate in dynamic routing protocols. A server, workstation, or IoT device typically holds a single static or DHCP-assigned default gateway IP address and resolves that address to a single Layer 2 MAC address via ARP (IPv4) or Neighbor Discovery (IPv6). If the router owning that gateway IP fails, reboots, or loses its uplink, every host in the subnet loses off-subnet connectivity until the gateway is replaced or its ARP/ND cache entry expires and points elsewhere.

First-Hop Redundancy Protocols (FHRPs) decouple the logical default gateway from any single physical router. Two or more routers share a Virtual IP (VIP) and a Virtual MAC (VMAC) address, coordinating ownership through periodic control messages so that failover completes in seconds or sub-seconds without requiring host reconfiguration.

## Why Hosts Need a Resilient First Hop

When a Linux or Windows host sends traffic to a remote prefix, the kernel consults its routing table, selects the default route (`0.0.0.0/0` or `::/0`), and performs an ARP or Neighbor Solicitation lookup for the next-hop gateway IP. Once resolved, the host caches the IP-to-MAC mapping for tens of seconds to several minutes.

If the primary router dies silently:
1. Hosts continue encapsulating packets with the dead router's destination MAC address.
2. Ethernet switches continue forwarding frames toward the dead router's port until their MAC address tables age out (typically 300 seconds).
3. Even if a backup router takes over the same VIP, hosts will not update their ARP/ND caches unless the new active router transmits a Gratuitous ARP (GARP) or Unsolicited Neighbor Advertisement (UNA) — or unless both routers share a deterministic Virtual MAC that moves cleanly at Layer 2.

```text
Host (192.0.2.10/24)
  Default GW: 192.0.2.1  --->  VMAC: 00:00:5e:00:01:0a
                                 |
          +----------------------+----------------------+
          | (Active owns VMAC)                          | (Backup listens)
   [Router A: Priority 150]                      [Router B: Priority 100]
   Physical IP: 192.0.2.2                        Physical IP: 192.0.2.3
```

## VRRPv3: Protocol Mechanics and Timers

Virtual Router Redundancy Protocol version 3 (VRRPv3, standardized in RFC 5798 and updated by RFC 9568) is the open, vendor-neutral FHRP for both IPv4 and IPv6. Unlike legacy HSRP (Cisco proprietary) or GLBP (Cisco proprietary load-balancing), VRRPv3 runs across Linux (`keepalived`, FRRouting), Arista EOS, Juniper Junos, Cisco IOS-XE/NX-OS, and SONiC.

### Addressing and Packet Format

VRRPv3 operates directly over IP using IP protocol number `112` (not TCP or UDP):

| Field | IPv4 Value | IPv6 Value |
| :--- | :--- | :--- |
| Destination IP | `224.0.0.18` (all-VRRP-routers multicast) | `ff02::12` (link-local all-VRRP-routers) |
| IP TTL / Hop Limit | `255` (mandatory; packets with TTL != 255 are dropped) | `255` (mandatory) |
| Virtual MAC (VRID `N`) | `00:00:5e:00:01:<VRID_hex>` | `00:00:5e:00:02:<VRID_hex>` |
| Source IP | Physical interface IPv4 | Interface link-local IPv6 (`fe80::/10`) |

Requiring a TTL/Hop Limit of `255` ensures that VRRP advertisements cannot originate from off-link attackers routed across a Layer 3 boundary.

### Elections, Skew Time, and Preemption

Each VRRP instance is identified by a Virtual Router ID (VRID, `1`–`255`) and assigned a priority (`1`–`254`; `255` is reserved for the router that owns the VIP as its actual physical interface IP, and `0` signals graceful shutdown).

- **Active (Master) Selection**: The router with the highest priority becomes Active. Ties break on the highest primary IP address.
- **Advertisement Interval**: VRRPv3 expresses `Max Advertise Interval` in centiseconds (default `100` cs = `1` second; sub-second intervals such as `10` cs = `100` ms are supported).
- **Master Down Interval**: Calculated as `(3 * Master_Adver_Interval) + Skew_time`, where `Skew_time = ((256 - Priority) * Master_Adver_Interval) / 256`. Including `Skew_time` prevents two backups with different priorities from promoting simultaneously.
- **Preemption**: Enabled by default in VRRP. When a higher-priority router recovers, it immediately reclaims the Active role.

> [!WARNING]
> Immediate preemption can cause blackholing if the recovering router's interfaces come up before its BGP/OSPF sessions or upstream links converge. Always configure a `preempt_delay` (e.g., 30–60 seconds) or disable preemption (`nopreempt`) on stateful firewall pairs.

### VRRP vs. HSRP vs. GLBP

| Feature | VRRPv3 (RFC 9568) | HSRP v2 (Cisco) | GLBP (Cisco) |
| :--- | :--- | :--- | :--- |
| Standard | Open IETF standard | Cisco proprietary | Cisco proprietary |
| Transport | IP protocol `112` | UDP port `1985` | UDP port `3222` |
| IPv6 Support | Native | Native (HSRPv2) | Native |
| Active-Active Data Plane | One active per VRID (use multiple VRIDs for load sharing) | One active per group | Single AVG assigns multiple AVF VMACs via ARP |
| Sub-second Failover | Native centisecond timers | Millisecond timers (`msec`) | Millisecond timers |

In modern multi-vendor environments, VRRPv3 is the standard choice when an L2-based FHRP is required. GLBP's single-VIP multiple-VMAC ARP round-robin behavior complicates firewall state synchronization and troubleshooting, and is largely superseded by EVPN anycast gateways or ECMP routing.

## Production Linux Implementation with `keepalived`

On Linux routers, load balancers, and Kubernetes ingress nodes, `keepalived` is the standard VRRP daemon. It manages virtual IPs via Netlink, creates `macvlan` interfaces (`use_vmac`) so the kernel answers ARP/ND using the standard VRRP Virtual MAC, and runs health-check scripts to demote priority if an upstream link or local service fails.

### Dual-Stack `keepalived.conf` with VMAC and Uplink Tracking

The following `/etc/keepalived/keepalived.conf` configures a redundant router pair (`VRID 51`) with VMACs, centisecond VRRPv3 timers, and an uplink health check:

```text
# /etc/keepalived/keepalived.conf (Primary Router)
global_defs {
    router_id edge-gw-01
    vrrp_version 3
    enable_script_security
    script_user root
}

vrrp_script chk_uplink {
    script "/usr/local/bin/check-uplink.sh"
    interval 2
    timeout 1
    fall 2
    rise 3
    weight -60
}

vrrp_sync_group VG_EDGE {
    group {
        VI_V4
        VI_V6
    }
}

vrrp_instance VI_V4 {
    state BACKUP
    interface eth0
    virtual_router_id 51
    priority 150
    advert_int 0.5
    nopreempt
    use_vmac vrrp.51
    vmac_xmit_base

    virtual_ipaddress {
        192.0.2.1/24
    }

    track_script {
        chk_uplink
    }
}

vrrp_instance VI_V6 {
    state BACKUP
    interface eth0
    virtual_router_id 51
    priority 150
    advert_int 0.5
    nopreempt
    use_vmac vrrp6.51
    vmac_xmit_base

    virtual_ipaddress {
        2001:db8:10::1/64
    }

    track_script {
        chk_uplink
    }
}
```

Key production details in this configuration:
- `state BACKUP` + `nopreempt`: Starting both nodes in `BACKUP` avoids a brief dual-active race during simultaneous boot, and `nopreempt` prevents unnecessary traffic shifts when a failed node recovers.
- `use_vmac` + `vmac_xmit_base`: Creates a `macvlan` interface carrying the standard `00:00:5e:00:01:33` (or `:02:33` for IPv6) MAC address for client traffic while sending VRRP advertisements from the underlying physical interface MAC (`vmac_xmit_base`), which satisfies strict switch port-security rules.
- `vrrp_sync_group`: Forces IPv4 and IPv6 instances to fail over together so dual-stack hosts never send IPv4 via Router A and IPv6 via Router B.

> [!NOTE]
> Public cloud VPCs (AWS, GCP, Azure) and many overlay networks drop Layer 2 multicast (`224.0.0.18`). In those environments, configure `unicast_src_ip` and `unicast_peer` in `keepalived.conf` and use cloud APIs or BGP/BFD instead of VMACs, since cloud hypervisors enforce source-MAC anti-spoofing.

### Kernel Sysctl Requirements for `use_vmac`

Linux kernels reject or misroute ARP replies on `macvlan` VMAC interfaces unless `rp_filter` and `arp_ignore` / `arp_announce` are tuned properly:

```bash
cat <<'EOF' | sudo tee /etc/sysctl.d/90-keepalived-vmac.conf
net.ipv4.conf.all.arp_ignore = 1
net.ipv4.conf.all.arp_announce = 2
net.ipv4.conf.all.rp_filter = 0
net.ipv4.conf.default.rp_filter = 0
EOF
sudo sysctl --system
```

Verify active VRRP state, VMAC creation, and wire advertisements:

```bash
ip -br link show type macvlan
ip addr show dev vrrp.51
sudo tcpdump -ni eth0 proto 112 -vv -c 4
```

## Anycast Gateways in EVPN/VXLAN Fabrics

Traditional active-passive FHRPs break down in modern data center leaf-spine fabrics running BGP EVPN and VXLAN. If two spine or border switches run VRRP across an L2-stretched VXLAN overlay:
- Traffic from a host on Leaf 3 destined for another subnet must hairpin to whichever border/leaf currently holds the VRRP Active role, wasting east-west fabric bandwidth.
- VRRP multicast advertisements must flood across the VXLAN BUM (Broadcast, Unknown unicast, Multicast) replication tree.

Modern fabrics replace VRRP with **Distributed Anycast Gateways**:
1. Every Top-of-Rack (ToR) leaf switch in a VLAN/VNI is configured with the **exact same gateway IP and the exact same Virtual MAC** (for example, `10.10.10.1/24` and `00:00:5e:00:01:01` or a fabric-wide anycast MAC).
2. Each leaf intercepts local host ARP/ND requests for `10.10.10.1` and responds locally with the shared anycast MAC.
3. Because every leaf routes locally at ingress (Symmetric IRB), packets leave the host, hit the directly connected leaf, and are routed immediately over the L3 spine underlay to the destination leaf.
4. If a leaf fails, the host's LACP/MLAG bond shifts traffic to the peer leaf, which already owns the identical IP and MAC—zero VRRP timers, zero GARP convergence delay.

```text
[Leaf-1] GW: 10.10.10.1 (MAC aa:bb:cc:00:00:01)
[Leaf-2] GW: 10.10.10.1 (MAC aa:bb:cc:00:00:01)
[Leaf-3] GW: 10.10.10.1 (MAC aa:bb:cc:00:00:01)
   |
[Host on Leaf-1] -> ARP 10.10.10.1 -> Answered locally by Leaf-1 -> Routed via VXLAN
```

## IPv6 First-Hop Redundancy Mechanics

IPv6 hosts learn their default routers from ICMPv6 Router Advertisements (RAs) rather than DHCPv6. Because hosts natively support storing multiple default routers in their Neighbor Cache / routing table, IPv6 offers two complementary redundancy mechanisms:

- **RA-Based Redundancy (RFC 4861 / RFC 4191)**: Both Router A and Router B send RAs with different Default Router Preferences (`high`, `medium`, `low`) and short `Router Lifetime` values (e.g., 15–30 seconds). Hosts prefer the `high` router and fall back to `medium` if Neighbor Unreachability Detection (NUD) detects failure.
- **VRRPv3 for IPv6**: Provides deterministic sub-second failover using a shared Virtual Link-Local IPv6 address (e.g., `fe80::1`) as the RA source and default gateway. Note that RFC 4862 Duplicate Address Detection (DAD) must be carefully coordinated or disabled on the VMAC so the backup router does not mark the VIP as `tentative` or `dadfailed` during failover.

## Failure Modes and Diagnostic Playbook

### Split-Brain (Dual-Active)

**Symptom**: Intermittent packet loss, asymmetric TCP resets, and rapidly flipping MAC entries on access switches.
**Cause**: VRRP advertisements (`224.0.0.18` / `ff02::12`, IP proto `112`) are blocked between the two routers by a host firewall (`nftables`/`iptables`), a misconfigured switch ACL, or a Spanning Tree / trunk VLAN mismatch. Both routers conclude the peer is dead and claim the VIP/VMAC simultaneously.
**Diagnosis**:
```bash
sudo tcpdump -ni eth0 'ip proto 112 or ip6 proto 112'
sudo nft list ruleset | grep -E '112|224\.0\.0\.18|ff02::12'
```
Fix by explicitly permitting IP protocol `112` on the VRRP interface in both directions and verifying L2 adjacency on the VLAN.

### Stale ARP/ND Caches on Switches or Endpoints

**Symptom**: Failover succeeds in `keepalived` logs, and the new Active router owns the VIP, yet hosts remain unreachable for 30–300 seconds.
**Cause**: The new Active router did not send Gratuitous ARP / Unsolicited NA frames, or the access switch rate-limited GARP/ARP packets (Control Plane Policing / Dynamic ARP Inspection dropping GARP from an untrusted port).
**Diagnosis**: Capture on the new Active router during failover (`tcpdump -ni eth0 arp or icmp6`) to confirm GARP (`arp who-has 192.0.2.1 tell 192.0.2.1`) or UNA (`neighbor advertisement 2001:db8:10::1`) is transmitted, and check switch DAI/ARP-inspection logs.

### Asymmetric Routing Across Stateful Firewalls

**Symptom**: New connections succeed briefly, then stall after the SYN-ACK or first data packet.
**Cause**: Router A is Active for VLAN 10, while Router B is Active for VLAN 20, and both run independent stateful firewalls (`conntrack`) without state synchronization (`conntrackd`). Client-to-server packets traverse Router A, while return packets traverse Router B, which drops them as invalid out-of-state packets.
**Fix**: Place all VLAN VRRP instances on a firewall pair into a single `vrrp_sync_group` and deploy `conntrackd` (or vendor HA state-sync) between the peers.

### Preemption Storms

**Symptom**: Gateway ownership flaps back and forth every few seconds, saturating logs and dropping traffic.
**Cause**: A tracked uplink script oscillates near its failure threshold while `preempt` is enabled with zero delay, or an interface link flaps continuously.
**Fix**: Add hysteresis to health checks (`fall 3`, `rise 5`), configure `preempt_delay 60` (or `nopreempt`), and verify physical/L2 link stability before re-enabling preemption.
