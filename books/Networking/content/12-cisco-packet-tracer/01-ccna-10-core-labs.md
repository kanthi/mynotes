# 10 Core CCNA Packet Tracer Labs (With Solutions)

These ten Cisco Packet Tracer labs cover the core hands-on skills tested by the CCNA 200-301 exam: basic device hardening and SSH, VLANs, 802.1Q trunks, router-on-a-stick inter-VLAN routing, LACP EtherChannel, static and default routing, single-area OSPF, DHCP server and relay, NAT overload (PAT), and standard and extended ACLs.

Adapted from Darshan Jain's CCNA Packet Tracer lab guide (`hexpivot.com/blog/ccna-packet-tracer-labs`). Unless a lab specifies otherwise, use a **Cisco 2911** or **4331** router and a **Cisco 2960** switch.

![CCNA Packet Tracer 10-lab progression from SSH hardening through ACLs](../../images/diagram-ccna-packet-tracer-labs.svg)

## The 10 Labs at a Glance

| # | Lab | Devices | Syllabus Area |
|---|---|---|---|
| 1 | Basic device setup and SSH | 1 router, 1 switch, 1 PC | Device management, security |
| 2 | VLANs and access ports | 1 switch, 4 PCs | Switching |
| 3 | Trunking between switches | 2 switches, 4 PCs | Switching |
| 4 | Router-on-a-stick inter-VLAN routing | 1 router, 1 switch, 2 PCs | Switching and routing |
| 5 | EtherChannel with LACP | 2 switches | Switching |
| 6 | Static and default routes | 3 routers | Routing |
| 7 | Single-area OSPF | 3 routers | Routing |
| 8 | DHCP server and relay | 2 routers, 1 switch, 2 PCs | IP services |
| 9 | NAT overload (PAT) | 2 routers, 1 PC | IP services |
| 10 | Standard and extended ACLs | 2 routers, 1 server, 2 PCs | Security |

## Lab 1: Basic Device Setup and SSH

**Topology:** `PC1` — `SW1` — `R1 (G0/0)`. Assign `PC1` the address `192.168.1.10/24` with default gateway `192.168.1.1`.

**Tasks:** Set the hostname, secure privileged EXEC mode, encrypt plaintext passwords, create a local admin user, generate a 2048-bit RSA keypair, enforce SSH version 2, disable Telnet on VTY lines, and bring up `G0/0`.

```cisco
R1(config)# hostname R1
R1(config)# enable secret Cisco@123
R1(config)# service password-encryption
R1(config)# ip domain-name hexpivot.lab
R1(config)# username admin privilege 15 secret Admin@123
R1(config)# crypto key generate rsa modulus 2048
R1(config)# ip ssh version 2
R1(config)# line vty 0 4
R1(config-line)# login local
R1(config-line)# transport input ssh
R1(config-line)# exit
R1(config)# interface g0/0
R1(config-if)# ip address 192.168.1.1 255.255.255.0
R1(config-if)# no shutdown
```

**Verify:** From `PC1`'s command prompt, run `ssh -l admin 192.168.1.1`. On `R1`, confirm SSHv2 is active with `show ip ssh`.

**Break-fix drill:** Change `transport input ssh` to `transport input none` on `line vty 0 4`, observe the refused connection from `PC1`, and pinpoint the cause with `show running-config | section line vty`.

## Lab 2: VLANs and Access Ports

**Topology:** `SW1` with `PC1` and `PC2` on `F0/1–2` in VLAN 10 (`SALES`, `192.168.10.0/24`) and `PC3` and `PC4` on `F0/3–4` in VLAN 20 (`HR`, `192.168.20.0/24`).

**Tasks:** Create VLANs 10 and 20 with descriptive names and assign the corresponding access ports.

```cisco
SW1(config)# vlan 10
SW1(config-vlan)# name SALES
SW1(config-vlan)# vlan 20
SW1(config-vlan)# name HR
SW1(config-vlan)# exit
SW1(config)# interface range f0/1 - 2
SW1(config-if-range)# switchport mode access
SW1(config-if-range)# switchport access vlan 10
SW1(config-if-range)# interface range f0/3 - 4
SW1(config-if-range)# switchport mode access
SW1(config-if-range)# switchport access vlan 20
```

**Verify:** Run `show vlan brief` on `SW1`. `PC1` should ping `PC2`, but not `PC3`—separate VLANs are separate broadcast domains and require a router or Layer 3 switch to communicate.

**Break-fix drill:** Move `F0/2` into VLAN 20 while leaving `PC2`'s IP in `192.168.10.0/24`, then explain why ARP fails between `PC1` and `PC2`.

## Lab 3: Trunking Between Switches

**Topology:** `SW1 G0/1` connected to `SW2 G0/1`. Each switch has one PC in VLAN 10 (`SALES`) and one PC in VLAN 20 (`HR`).

**Tasks:** Configure `G0/1` on both switches as an 802.1Q trunk with native VLAN 99 and an explicit allowed VLAN list (`10,20,99`). Create VLANs `10`, `20`, and `99` on both switches.

```cisco
SW1(config)# interface g0/1
SW1(config-if)# switchport mode trunk
SW1(config-if)# switchport trunk native vlan 99
SW1(config-if)# switchport trunk allowed vlan 10,20,99
```

Repeat the same interface and VLAN configuration on `SW2`.

**Verify:** Run `show interfaces trunk` on both switches to verify status `trunking`, native VLAN `99`, and allowed/active VLANs. PCs in VLAN 10 on `SW1` and `SW2` should ping each other across the trunk.

**Break-fix drill:** Remove VLAN 10 from the allowed list on `SW2 G0/1`, observe CDP/STP behavior vs. data-plane loss, and restore it after confirming with `show interfaces trunk`.

## Lab 4: Router-on-a-Stick Inter-VLAN Routing

**Topology:** `SW1 G0/1` (configured as an 802.1Q trunk) connected to `R1 G0/0`. `PC1` is in VLAN 10 (`192.168.10.10/24`, gateway `192.168.10.1`) and `PC2` is in VLAN 20 (`192.168.20.10/24`, gateway `192.168.20.1`).

**Tasks:** Bring up the physical parent interface `G0/0` on `R1` and configure dot1Q subinterfaces for VLANs 10 and 20.

```cisco
R1(config)# interface g0/0
R1(config-if)# no shutdown
R1(config-if)# interface g0/0.10
R1(config-subif)# encapsulation dot1Q 10
R1(config-subif)# ip address 192.168.10.1 255.255.255.0
R1(config-subif)# interface g0/0.20
R1(config-subif)# encapsulation dot1Q 20
R1(config-subif)# ip address 192.168.20.1 255.255.255.0
```

**Verify:** Run `show ip interface brief` on `R1` (both subinterfaces should be `up/up`). `PC1` should now ping `PC2` via `R1`.

**Break-fix drill:** Shut down the physical `G0/0` interface and notice how both subinterfaces immediately transition to `administratively down`.

## Lab 5: EtherChannel with LACP

**Topology:** `SW1 G0/1` and `G0/2` connected directly to `SW2 G0/1` and `G0/2`.

**Tasks:** Bundle the two Gigabit links into `Port-channel 1` using IEEE 802.3ad LACP and configure the logical `Port-channel 1` interface as a trunk.

```cisco
SW1(config)# interface range g0/1 - 2
SW1(config-if-range)# channel-group 1 mode active
SW1(config-if-range)# exit
SW1(config)# interface port-channel 1
SW1(config-if)# switchport mode trunk
```

On `SW2`, configure `channel-group 1 mode active` (or `passive`) on `g0/1 - 2` and set `interface port-channel 1` to `switchport mode trunk`.

**Verify:** Run `show etherchannel summary`. Confirm `Po1(SU)` (Layer 2, in-use) with both member ports flagged `(P)` (bundled in port-channel). Spanning Tree now treats `Po1` as a single logical link.

**Break-fix drill:** Set both switches to `mode passive` and verify why the bundle fails to form (LACP requires at least one `active` side).

## Lab 6: Static and Default Routes

**Topology:** `R1` — `R2` — `R3` in a linear chain.
- `R1` LAN: `10.1.1.0/24`
- `R3` LAN: `10.3.3.0/24`
- `R1`–`R2` link: `172.16.12.0/30` (`R1` = `.1`, `R2` = `.2`)
- `R2`–`R3` link: `172.16.23.0/30` (`R2` = `.1`, `R3` = `.2`)

**Tasks:** Configure default routes on stub routers `R1` and `R3`, and specific static routes to each remote LAN on `R2`.

```cisco
R1(config)# ip route 0.0.0.0 0.0.0.0 172.16.12.2

R2(config)# ip route 10.1.1.0 255.255.255.0 172.16.12.1
R2(config)# ip route 10.3.3.0 255.255.255.0 172.16.23.2

R3(config)# ip route 0.0.0.0 0.0.0.0 172.16.23.1
```

**Verify:** Run `show ip route static` on each router, then ping from a host in `R1`'s LAN (`10.1.1.0/24`) to a host in `R3`'s LAN (`10.3.3.0/24`).

**Break-fix drill:** Remove the `10.1.1.0/24` static route on `R2`, trace why pings fail on the return path even though forward traffic reaches `R3`, and confirm with `show ip route`.

## Lab 7: Single-Area OSPF

**Topology:** Reuse the three-router chain from Lab 6 (`R1` — `R2` — `R3`) after removing all static and default routes.

**Tasks:** Enable OSPFv2 process `1` in `area 0` on all three routers with explicit router IDs (`1.1.1.1`, `2.2.2.2`, `3.3.3.3`) and mark LAN-facing interfaces passive so OSPF does not send Hellos toward end hosts.

```cisco
R1(config)# router ospf 1
R1(config-router)# router-id 1.1.1.1
R1(config-router)# network 10.1.1.0 0.0.0.255 area 0
R1(config-router)# network 172.16.12.0 0.0.0.3 area 0
R1(config-router)# passive-interface g0/0
```

Configure `R2` (`router-id 2.2.2.2`, networks `172.16.12.0 0.0.0.3` and `172.16.23.0 0.0.0.3` in `area 0`) and `R3` (`router-id 3.3.3.3`, networks `10.3.3.0 0.0.0.255` and `172.16.23.0 0.0.0.3` in `area 0`, plus `passive-interface g0/0`) in the same way.

**Verify:** Confirm `FULL` adjacencies with `show ip ospf neighbor` and verify remote LANs appear as `O` routes in `show ip route ospf`.

**Break-fix drill:** Accidentally set `passive-interface` on the transit link between `R1` and `R2`, watch the adjacency drop after the dead timer expires, and diagnose with `show ip ospf interface brief`.

## Lab 8: DHCP Server and Relay

**Topology:** `R1` acts as the centralized DHCP server. Client PCs sit on `R2`'s LAN (`192.168.50.0/24`, gateway `192.168.50.1` on `R2 G0/0`). `R1` and `R2` are connected via `172.16.12.0/30` (`R1` = `172.16.12.1`) with working Layer 3 routing between them.

**Tasks:** Configure an excluded address range and DHCP pool on `R1`, then configure `ip helper-address` on `R2`'s LAN interface to relay client DHCP broadcasts as unicast packets to `R1`.

```cisco
R1(config)# ip dhcp excluded-address 192.168.50.1 192.168.50.10
R1(config)# ip dhcp pool LAN50
R1(dhcp-config)# network 192.168.50.0 255.255.255.0
R1(dhcp-config)# default-router 192.168.50.1
R1(dhcp-config)# dns-server 8.8.8.8

R2(config)# interface g0/0
R2(config-if)# ip helper-address 172.16.12.1
```

**Verify:** Switch the PCs on `R2`'s LAN to DHCP and confirm they receive addresses starting at `192.168.50.11`. On `R1`, check active leases with `show ip dhcp binding`.

**Break-fix drill:** Remove `ip helper-address` from `R2 G0/0` and renew DHCP on a PC; observe the APIPA fallback (`169.254.x.x`) because routers do not forward L2 broadcasts by default.

## Lab 9: NAT Overload (PAT)

**Topology:** `PC` (`192.168.1.10/24`) — `R1` (inside `G0/0` `192.168.1.1/24`, outside `G0/1` `203.0.113.2/30`) — `ISP` router (`203.0.113.1/30`) with loopback `8.8.8.8/32` simulating the Internet.

**Tasks:** Match the inside LAN with a standard ACL, enable interface-based PAT (`overload`) on `G0/1`, tag inside and outside interfaces, and install a default route toward the ISP.

```cisco
R1(config)# access-list 1 permit 192.168.1.0 0.0.0.255
R1(config)# ip nat inside source list 1 interface g0/1 overload
R1(config)# interface g0/0
R1(config-if)# ip nat inside
R1(config-if)# interface g0/1
R1(config-if)# ip nat outside
R1(config-if)# exit
R1(config)# ip route 0.0.0.0 0.0.0.0 203.0.113.1
```

**Verify:** Ping `8.8.8.8` from `PC`, then run `show ip nat translations` and `show ip nat statistics` on `R1` to inspect inside-local to inside-global port mappings.

**Break-fix drill:** Omit `ip nat outside` on `G0/1` and observe why `show ip nat translations` stays empty and `ISP` drops the unroutable `192.168.1.10` source address.

## Lab 10: Standard and Extended ACLs

**Topology:** `PC1` (`192.168.10.10/24`) and `PC2` (`192.168.10.20/24`) behind `R1 G0/0`. A web server (`10.0.0.100/24`) sits behind `R2` with full routing between `R1` and `R2`.

**Tasks:**
- **Task A (Standard ACL on VTY):** Allow only `PC1` to SSH into `R1`.
- **Task B (Extended Named ACL on `G0/0` inbound):** Allow `PC2` to reach the web server on HTTP (TCP 80) and HTTPS (TCP 443) only, block all other traffic from `PC2`, and permit all other hosts.

```cisco
R1(config)# access-list 10 permit host 192.168.10.10
R1(config)# line vty 0 4
R1(config-line)# access-class 10 in

R1(config)# ip access-list extended PC2-WEB
R1(config-ext-nacl)# permit tcp host 192.168.10.20 host 10.0.0.100 eq 80
R1(config-ext-nacl)# permit tcp host 192.168.10.20 host 10.0.0.100 eq 443
R1(config-ext-nacl)# deny ip host 192.168.10.20 any
R1(config-ext-nacl)# permit ip any any
R1(config-ext-nacl)# exit
R1(config)# interface g0/0
R1(config-if)# ip access-group PC2-WEB in
```

**Verify:** Run `show access-lists` on `R1` and confirm hit counters increment. `PC1` can SSH to `R1` (while `PC2` cannot), and `PC2` can open the web server over HTTP/HTTPS but cannot ping `10.0.0.100`.

**Break-fix drill:** Remove the final `permit ip any any` entry in `PC2-WEB` and observe how the implicit `deny ip any any` at the end of every Cisco ACL blocks `PC1` as well.

## Common CCNA Packet Tracer Pitfalls

- **PCs in different VLANs cannot ping each other:** Expected behavior at Layer 2. Add router-on-a-stick (Lab 4) or SVIs on a Layer 3 switch (Cisco 3650) with `ip routing` enabled.
- **Trunk mismatch warnings:** Ensure both ends of an 802.1Q trunk share the exact same `switchport trunk native vlan` and allowed VLANs.
- **Forgotten `no shutdown` on router interfaces:** Cisco router interfaces default to `administratively down`, unlike switch ports.
- **Extended vs. standard ACL placement:** Place extended ACLs close to the source (`R1 G0/0 in` in Lab 10) so unwanted packets are dropped before crossing the WAN; apply standard ACLs close to the destination (or directly on `line vty` via `access-class`).
