# Lesson 22 — Ports for Access Points, Virtualized Hosts and Appliances

## Why this matters on the exam

Not every endpoint is a simple access port. CCNA tests matching the exact switch port type—access, trunk, native VLAN, PortFast trunk, or LACP bundle—to APs (Local vs. FlexConnect), hypervisors, firewalls, and load balancers.

## One simple question

Before configuring any infrastructure switch port, ask: **"How many VLANs must cross this cable?"**
- **One VLAN** → `switchport mode access`
- **Multiple VLANs** → `switchport mode trunk` (explicit `allowed vlan` + matching `native vlan`)

## Access points

### Local mode at HQ
A Lightweight AP in **Local mode** tunnels all client SSIDs inside a single CAPWAP tunnel to the WLC using only the AP's management IP. Therefore, its switch port is a plain **access port** in the AP management VLAN (with PoE+):
```cisco
HQ-ACC1(config)# interface g0/10
HQ-ACC1(config-if)# description HQ-AP01-LocalMode
HQ-ACC1(config-if)# switchport mode access
HQ-ACC1(config-if)# switchport access vlan 90
HQ-ACC1(config-if)# spanning-tree portfast
```

### FlexConnect at the branch
A **FlexConnect** AP drops branch client SSIDs directly onto local branch VLANs while managing CAPWAP over its management VLAN. Its switch port **must be an 802.1Q trunk** whose **native VLAN** is the AP management VLAN:
```cisco
BR1-SW1(config)# interface g0/10
BR1-SW1(config-if)# description BR1-AP01-FlexConnect
BR1-SW1(config-if)# switchport mode trunk
BR1-SW1(config-if)# switchport trunk native vlan 90
BR1-SW1(config-if)# switchport trunk allowed vlan 10,50,90
HQ-ACC1(config-if)# spanning-tree portfast trunk
```

### The sign of a wrong port
If a FlexConnect AP is plugged into an **access** port, the AP itself joins the WLC (because its untagged management frames work), **but wireless clients get `169.254.x.x` APIPA** because the switch drops all tagged client VLAN frames!

## Hosts with virtual machines

Hypervisors (ESXi, KVM, Hyper-V) host VMs across multiple VLANs over a vSwitch:
- Configure `switchport mode trunk` with explicit `allowed vlan` matching **every** host in the cluster.
- Add `spanning-tree portfast trunk` so the host NIC doesn't stall 30 seconds during boot.

### Bundle or no bundle?
- **LACP Port-Channel (`channel-group X mode active`):** Use when the hypervisor connects dual NICs to a single switch stack (or vPC/MLAG pair) and vSwitch teaming is set to LACP.
- **Independent active/standby trunks (no EtherChannel):** Use when dual NICs connect to two **independent** switches without stacking/MLAG (standard ESXi "Route based on originating virtual port"). Never bundle links going to two unstacked switches!

## Appliances: load balancer and firewall

Firewalls and load balancers sit between zones (Outside/WAN, DMZ, Inside) using either:
- Dedicated physical interfaces per zone (access or routed L3 ports), or
- Redundant 802.1Q trunk bundles carrying Inside, DMZ, and Transit VLANs.

### One VLAN missing on one uplink
In active/standby appliance pairs or dual-homed hosts, forgetting one VLAN on the **secondary** switch port stays invisible for months—until failover happens and only that single VLAN goes black.

### Use case: the shop that keeps selling

NetCo's Flagship Store uses FlexConnect APs so handheld barcode scanners keep talking to the local POS server even if the ISP fiber is cut. During a planned ISP outage, scanners keep working—except the guest SSID fails because VLAN 50 was missing from `switchport trunk allowed vlan` on `BR1-SW1 G0/10`. Adding `switchport trunk allowed vlan add 50` makes both SSIDs survive WAN outages cleanly.

## Summary

Match port mode to VLAN count: Local-mode APs take access ports, while FlexConnect APs, hypervisors, and multi-zone appliances require disciplined trunks with identical VLAN lists across redundant uplinks.

## Key Takeaways

- **Local-mode AP** = **access port**; **FlexConnect AP** = **trunk port** (native = AP management VLAN).
- Hypervisor uplinks use `switchport mode trunk` + `spanning-tree portfast trunk`.
- Only build LACP bundles across two switches if they are stacked (StackWise) or support MLAG/vPC.

## Exercise

### Exercise 22 — Ports for access points and a server

1. In Packet Tracer, connect `HQ-AP1` (Local mode), `BR1-AP1` (FlexConnect), and `ESXi-01` (Server) to your NetCo switches.
2. Configure `HQ-AP1`'s port as access VLAN 90, `BR1-AP1`'s port as trunk (`native vlan 90`, `allowed vlan 10,50,90`), and `ESXi-01`'s port as trunk (`allowed vlan 30,31,99`, `spanning-tree portfast trunk`).
3. Verify all three with `show interfaces status` and `show interfaces trunk`.

## Quiz

### Quiz 22 — Infrastructure ports

1. Which switch port configuration is required for a Cisco Lightweight AP operating in **FlexConnect (local switching)** mode?
   - A. Access port in VLAN 1
   - B. 802.1Q trunk with the AP management VLAN as native VLAN and client VLANs allowed
   - C. Layer 3 routed port (`no switchport`)
   - D. Passive LACP access port
2. A FlexConnect AP successfully registers with the HQ WLC, yet branch Wi-Fi clients cannot obtain IP addresses from VLAN 10. What is the most likely switch port error?
   - A. Missing PoE
   - B. The switch port is configured as an access port instead of a trunk allowing VLAN 10
   - C. Wrong SSH version
   - D. OSPF dead timer mismatch
3. Why should you add `spanning-tree portfast trunk` on a hypervisor's trunk uplink?
   - A. To disable 802.1Q tagging
   - B. So the server NIC enters STP forwarding immediately on link-up without waiting 30 seconds
   - C. To turn the port into an access port
   - D. To enable LACP automatically
4. When is it **invalid** to configure a single LACP EtherChannel across two uplinks from a server?
   - A. When both uplinks connect to the same switch
   - B. When both uplinks connect to a Catalyst StackWise stack
   - C. When the two uplinks connect to two completely independent, unstacked switches
   - D. When carrying multiple VLANs

### Quiz 22 — Answer key and explanations

1. **B** — FlexConnect APs send management untagged (native VLAN) and tag local client SSIDs onto branch VLANs.
2. **B** — Untagged management traffic works on an access port, so the AP joins the WLC, while tagged client VLAN 10 frames are dropped.
3. **B** — `portfast trunk` skips Listening/Learning delays on trunk ports facing non-switching hosts like hypervisors.
4. **C** — Standard LACP requires both links to terminate on the same logical switch control plane (single switch, stack, or MLAG/vPC).
