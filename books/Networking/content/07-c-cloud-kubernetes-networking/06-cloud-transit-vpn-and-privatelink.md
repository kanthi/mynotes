---
title: '06. Cloud Transit, Hybrid BGP/IPSec, and PrivateLink'
---

# Cloud Transit, Hybrid BGP/IPSec, and PrivateLink

Connecting dozens of VPCs/VNets and on-premises data centers requires a structured **hub-and-spoke transit layer** (AWS Transit Gateway, Azure Virtual WAN, GCP Network Connectivity Center) paired with **BGP over IPSec / Direct Connect** and **PrivateLink** for zero-internet SaaS/internal service exposure.

## Hybrid Transit Architecture

```text
On-Premises Data Center (FRR / Edge Router)
   ├── Primary: Direct Connect / Interconnect (10G, eBGP + BFD)
   └── Backup:  Site-to-Site IPSec VPN (ECMP / AS-PATH prepended eBGP)
        |
        v
[ Cloud Transit Hub (AWS TGW / GCP NCC) ]
   ├── Spoke VPC A (Prod)      <-- Route Table isolation (no East-West to Dev)
   ├── Spoke VPC B (SharedSvc) <-- PrivateLink Endpoint Service (no overlapping CIDR issues!)
   └── Egress VPC              <-- Centralized NAT + DNS + Firewall inspection
```

## Key Design Patterns

- **Symmetric routing on active/active links:** If you run two BGP/IPSec tunnels or Direct Connect circuits into stateful firewalls, use identical `LOCAL_PREF` / `MED` and `conntrack` sync—or use stateless transit routers and place stateful inspection in a centralized inspection VPC.
- **Overlapping CIDRs with PrivateLink:** When acquiring companies or onboarding BYOC customers whose VPCs also use `10.0.0.0/16`, expose services via **AWS PrivateLink / GCP Private Service Connect** rather than VPC peering—consumers reach a local endpoint ENI without L3 routing conflicts.
- **MTU across cloud IPSec:** Cloud VPN gateways typically cap tunnel MTU at `1400–1440` bytes (`MSS 1360`). Clamp TCP MSS on both sides so large TLS handshakes never black-hole.
## Interconnect Architecture Diagram & CIDR Overlap Audit Lab

![Cloud transit gateway hub-and-spoke routing versus PrivateLink unidirectional service endpoint](../../images/diagram-net-cloud-transit-privatelink.svg)

Check a list of VPC CIDRs for overlaps before attaching them to a Transit Gateway (overlaps force NAT or PrivateLink):

```python
import ipaddress

vpcs = [
    ("prod-app", ipaddress.ip_network("10.10.0.0/16")),
    ("prod-db",  ipaddress.ip_network("10.20.0.0/16")),
    ("partner",  ipaddress.ip_network("10.10.128.0/17")),
]

for i, (n1, net1) in enumerate(vpcs):
    for n2, net2 in vpcs[i + 1:]:
        if net1.overlaps(net2):
            print(f"OVERLAP: {n1} ({net1}) <-> {n2} ({net2}) -> use PrivateLink!")
```

## Runnable FRR Edge Config: Primary Direct Connect + IPSec Backup

On your on-premises FRR edge router, prefer the Direct Connect peer via `LOCAL_PREF 200` and fast BFD failover, while prepending `AS-PATH` on the IPSec backup tunnel and clamping TCP MSS to `1360` bytes:

```text
! /etc/frr/frr.conf
router bgp 65010
 bgp router-id 10.255.0.1
 neighbor 169.254.10.1 remote-as 64512
 neighbor 169.254.10.1 description cloud-dx-primary
 neighbor 169.254.10.1 bfd
 neighbor 169.254.20.1 remote-as 64512
 neighbor 169.254.20.1 description cloud-ipsec-backup
 !
 address-family ipv4 unicast
  network 10.100.0.0/16
  neighbor 169.254.10.1 route-map DX-IN in
  neighbor 169.254.10.1 route-map DX-OUT out
  neighbor 169.254.20.1 route-map VPN-IN in
  neighbor 169.254.20.1 route-map VPN-OUT out
 exit-address-family
!
route-map DX-IN permit 10
 set local-preference 200
route-map DX-OUT permit 10
route-map VPN-IN permit 10
 set local-preference 100
route-map VPN-OUT permit 10
 set as-path prepend 65010 65010
```

Clamp TCP MSS on the IPSec tunnel interface (`vti0`) using `nftables` so TLS handshakes never stall behind a `1400`-byte cloud VPN MTU:

```bash
sudo nft add table inet mss_clamp
sudo nft add chain inet mss_clamp forward '{ type filter hook forward priority mangle; policy accept; }'
sudo nft add rule inet mss_clamp forward oifname "vti0" tcp flags syn tcp option maxseg size set 1360
```
