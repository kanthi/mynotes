# Lesson 07 — Hypervisors, Virtual Machines and Containers

## Why this matters on the exam

Enterprise server farms rarely run one OS per physical NIC. CCNA expects you to understand how hypervisors, virtual switches, and containers connect to physical Catalyst switch ports.

## Why virtualization exists

Physical servers running a single application often sit at 10–15% CPU utilization. Virtualization partitions one physical host's CPU, RAM, storage, and NICs across many isolated workloads—cutting power, rack space, and provisioning time.

## Type 1 and Type 2 hypervisors

| Type | Architecture | Examples | Typical Use |
|---|---|---|---|
| **Type 1 (Bare-Metal)** | Runs directly on physical server hardware; no host OS | VMware ESXi, KVM, Microsoft Hyper-V, Proxmox | Production data centers and NetCo's server cluster |
| **Type 2 (Hosted)** | Runs as an application on top of Windows/macOS/Linux | VMware Workstation/Fusion, VirtualBox, UTM | Engineer laptops and local study labs |

## The virtual network inside a host

Inside a Type 1 hypervisor, a **virtual switch (vSwitch)** connects VM virtual NICs (**vNICs**) to physical server NICs (**pNICs** / uplinks):
- **Port groups** map VMs onto specific VLANs (e.g., `PG-Web-VLAN30`, `PG-DB-VLAN31`).
- Traffic between two VMs on the same host and same VLAN stays inside the vSwitch in RAM and never touches the physical switch.
- Traffic leaving the host is **802.1Q-tagged** by the vSwitch before exiting the pNIC.

## What the switch port must provide

Because one physical server carries VMs across multiple VLANs plus hypervisor management traffic:
- Configure the physical Catalyst switch port as an **802.1Q trunk** (`switchport mode trunk`), pruning allowed VLANs to only those needed (`switchport trunk allowed vlan 30,31,99`).
- Enable **`spanning-tree portfast trunk`** so the server uplink transitions immediately to forwarding without a 30-second delay.
- Pair two pNICs across redundant switches (or an LACP Port-Channel) for high availability.

## Containers

**Containers** (Docker, containerd, Kubernetes pods) share the **host operating system kernel** rather than booting a separate guest OS per workload. They start in milliseconds, use megabytes of RAM, and package an app with its exact libraries.

| Feature | Virtual Machine (VM) | Container |
|---|---|---|
| Guest OS | Full separate OS kernel per VM | Shares host Linux kernel |
| Boot time | Tens of seconds to minutes | Milliseconds to seconds |
| Isolation | Hardware-assisted hypervisor | Linux namespaces & cgroups |
| Footprint | Gigabytes | Tens to hundreds of megabytes |

## Containers and their addresses

Container runtimes create virtual Ethernet pairs (`veth`) attached to an internal Linux bridge (`docker0` or a CNI plugin like Cilium/Calico). Containers receive private bridge/overlay IPs and reach the outside network via **NAT/PAT** (port publishing `-p 8080:80`) or routed pod CIDRs.

## Why this matters to a network engineer

When a VM moves via **vMotion / live migration** from Host A to Host B, its MAC address suddenly appears on a different switch port (sending a Gratuitous ARP). If the destination switch port is missing that VM's VLAN on its trunk—or has strict static Port Security—the VM immediately loses connectivity.

### Use case: thirty servers, two hosts, half a network

NetCo migrates 30 VMs across two ESXi hosts (`ESXi-01` and `ESXi-02`). Everything works until `ESXi-01` enters maintenance mode and live-migrates all VMs to `ESXi-02`. Instantly, every VLAN 31 database VM goes dark. Running `show interfaces trunk` on `HQ-DIST1` reveals that `ESXi-02`'s switch port only allows VLANs `30,99`—VLAN `31` was omitted when `ESXi-02` was cabled. Adding `switchport trunk allowed vlan add 31` restores all database VMs immediately.

## Summary

Virtualization shifts switching inside the server via vSwitches and container bridges, making consistent 802.1Q trunk VLAN lists across all hypervisor switch ports critical.

## Key Takeaways

- **Type 1** hypervisors run directly on bare metal (ESXi, KVM); **Type 2** run on top of a host OS.
- **Containers** share the host OS kernel; **VMs** each run a full guest OS.
- Physical switch ports facing hypervisors are almost always **802.1Q trunks** with matching allowed VLANs across every cluster node.

## Exercise

### Exercise 07 — Virtual machines without a network

1. In Packet Tracer, connect two servers (`ESXi-01`, `ESXi-02` modeled with switches/servers behind them or dual-VLAN sub-links) to `HQ-DIST1` (`G1/0/1` and `G1/0/2`).
2. Configure `G1/0/1` as a trunk allowing VLANs `30,31,99`, and intentionally omit VLAN `31` on `G1/0/2`.
3. Inspect both uplinks with `show interfaces trunk` and add VLAN `31` non-destructively using `switchport trunk allowed vlan add 31`.

## Quiz

### Quiz 07 — Virtualization

1. What is the key architectural difference between a container and a virtual machine?
   - A. Containers require a Type 1 hypervisor; VMs do not
   - B. Containers share the host OS kernel, whereas each VM runs its own guest OS
   - C. VMs cannot use VLAN tags
   - D. Containers always use public IPv4 addresses
2. Which hypervisor category includes VMware ESXi and KVM running directly on server hardware?
   - A. Type 0
   - B. Type 1 (Bare-Metal)
   - C. Type 2 (Hosted)
   - D. Container Engine
3. A VM hosting VLAN 31 loses network connectivity immediately after live-migrating from Host A to Host B. What is the most likely switch misconfiguration on Host B's uplink?
   - A. Missing `ip routing`
   - B. VLAN 31 is missing from `switchport trunk allowed vlan` on Host B's switch port
   - C. Host B has `no ip domain-lookup`
   - D. OSPF area mismatch
4. Why do hypervisor switch uplinks normally use `switchport mode trunk` instead of `access`?
   - A. To increase copper length beyond 100 m
   - B. To carry tagged frames for multiple VM VLANs over the same physical NIC
   - C. To disable Ethernet FCS checking
   - D. To convert IPv4 to IPv6

### Quiz 07 — Answer key and explanations

1. **B** — Containers isolate processes with kernel namespaces/cgroups while sharing the host kernel; VMs virtualize hardware and boot a full guest OS.
2. **B** — Bare-metal hypervisors (ESXi, KVM, Hyper-V) are Type 1.
3. **B** — Every host in a virtualization cluster must have identical allowed VLANs on its switch trunk ports so live-migrated VMs retain connectivity.
4. **B** — A hypervisor vSwitch tags traffic from different VM port groups using 802.1Q over shared physical uplinks.
