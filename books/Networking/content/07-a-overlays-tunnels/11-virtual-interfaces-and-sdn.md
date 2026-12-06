# Virtual Interfaces and Software-Defined Networks

Container runtimes, hypervisors, and Software-Defined Networking (SDN) controllers build complex virtual topologies out of a small set of Linux kernel primitives: virtual Ethernet pairs, network namespaces, bridges, `tap`/`tun` devices, and programmable datapaths such as Open vSwitch (OVS) or eBPF/XDP. Understanding how a packet crosses these boundaries explains both how local virtual switching works and how an SDN controller seamlessly migrates workloads across physical hosts.

## Linux Virtual Interface Primitives

Each virtual interface type in the Linux kernel serves a distinct role in connecting user-space processes, containers, and VMs to the host network stack:

| Interface Type | Layer | Primary Role | Key Characteristic |
| :--- | :--- | :--- | :--- |
| `veth` | L2 | Point-to-point virtual patch cable | Always created in pairs; packets transmitted on one end arrive immediately on the peer. |
| `bridge` | L2 | Software Ethernet switch | Learns MACs in an FDB, forwards/floods per VLAN, optionally runs IGMP snooping. |
| `tap` | L2 | User-space Ethernet device | Exposes raw Ethernet frames to a process (QEMU/KVM VMs) via `/dev/net/tun`. |
| `tun` | L3 | User-space IP device | Exposes raw IP packets without Ethernet headers (WireGuard userspace, OpenVPN, MASQUE). |
| `macvlan` / `ipvlan` | L2 / L3 | Sub-interface multiplexing | Shares a parent NIC without a software bridge; `ipvlan` shares the parent MAC. |
| `vxlan` / `geneve` | L2-over-L3 | Overlay tunnel endpoint (VTEP) | Encapsulates L2 frames in UDP for transport across an IP underlay. |

### Building and Inspecting a Namespace + Bridge Topology

A container network is fundamentally a network namespace (`netns`) connected to a host bridge via a `veth` pair. You can reproduce this exact plumbing with `iproute2`:

```bash
# Create two isolated network namespaces and a host bridge
sudo ip netns add ns-a
sudo ip netns add ns-b
sudo ip link add br-sdn type bridge vlan_filtering 1
sudo ip link set br-sdn up

# Create veth pairs and attach host ends to the bridge
sudo ip link add veth-a type veth peer name eth0-a
sudo ip link add veth-b type veth peer name eth0-b

sudo ip link set veth-a master br-sdn up
sudo ip link set veth-b master br-sdn up

# Move container ends into namespaces and assign IPs
sudo ip link set eth0-a netns ns-a
sudo ip link set eth0-b netns ns-b

sudo ip -n ns-a addr add 10.20.0.10/24 dev eth0-a
sudo ip -n ns-a link set lo up && sudo ip -n ns-a link set eth0-a up

sudo ip -n ns-b addr add 10.20.0.20/24 dev eth0-b
sudo ip -n ns-b link set lo up && sudo ip -n ns-b link set eth0-b up

# Verify connectivity and inspect learned MACs on the bridge
sudo ip netns exec ns-a ping -c 2 10.20.0.20
bridge fdb show br br-sdn
```

When `ns-a` pings `ns-b`, the ARP broadcast enters `eth0-a`, traverses the `veth` pair to `veth-a`, and enters `br-sdn`. The bridge records `eth0-a`'s MAC on port `veth-a`, floods the ARP request to `veth-b`, receives the ARP reply, and switches subsequent ICMP packets directly in kernel space.

> [!TIP]
> On hosts with `iptables` or `docker` installed, `br_netfilter` may be loaded with `net.bridge.bridge-nf-call-iptables=1`. This forces pure L2 bridged frames through the host's L3 `FORWARD` chain, silently dropping inter-container traffic if the host firewall policy defaults to `DROP`. Check `sysctl net.bridge.bridge-nf-call-iptables` whenever bridged packets vanish without reaching the peer.

## Separating Control Plane from Data Plane in SDN

On a standalone host, `br-sdn` learns MAC addresses reactively via flooding. Across a multi-rack cluster or cloud availability zone, flooding L2 broadcasts across physical switches does not scale and breaks when a VM or pod live-migrates to another rack.

SDN architectures split the network into two planes:

1. **Data plane (Hypervisor vSwitch / eBPF datapath)**: Each compute host runs a programmable switch (OVS with `ovs-vswitchd` and kernel `openvswitch` module, or Cilium's eBPF programs attached to `tc`/`XDP` hooks) plus a VXLAN/Geneve tunnel endpoint (VTEP).
2. **Control plane (SDN Controller)**: A centralized or distributed controller (such as OVN `ovn-northd`/`ovn-controller`, or Kubernetes CNI agents watching the API server) tracks which host currently owns each VM/pod IP and MAC, and pushes exact forwarding rules down to every host's data plane.

![Before a move a bridge forwards locally; after the move two tunnel endpoints carry tenant frames across an IP fabric while a controller distributes endpoint mappings separately.](../../images/diagram-vm-move-sdn.svg)

## Tracing a Workload Live Migration

When VM-2 migrates from Host A to Host B while keeping its IP (`10.20.0.20`) and MAC (`52:54:00:aa:bb:20`):

1. **Before the move**: VM-1 and VM-2 sit on Host A's local bridge. Frames pass directly between `tap1` and `tap2` in memory without leaving the host or touching the physical fabric.
2. **During and after the move**: VM-2's `tap2` is created on Host B. Host B's local agent notifies the SDN controller that `52:54:00:aa:bb:20` (`10.20.0.20`) now resides behind Host B's VTEP IP (`192.0.2.12`).
3. **Control-plane update**: The controller pushes an updated flow/FDB entry to Host A's vSwitch: destination MAC `52:54:00:aa:bb:20` is no longer local `tap2`, but rather the Geneve/VXLAN tunnel port with remote VTEP `192.0.2.12` and the tenant's VNI.
4. **Data-plane forwarding**: VM-1's next frame hits Host A's vSwitch, is encapsulated in Geneve/VXLAN with outer destination `192.0.2.12`, crosses the IP underlay fabric via standard ECMP routing, is decapsulated at Host B's VTEP, and is delivered to `tap2`.

Because the controller distributes MAC-to-VTEP mappings proactively, Host A never needs to flood unknown-unicast frames across the underlay, and ARP requests from VM-1 can be answered locally by Host A's vSwitch (ARP suppression/proxy).

## Programmable Datapaths: OVS vs. eBPF/XDP

In 2025–2026 production clusters, two datapath architectures dominate Linux host networking:

- **Open vSwitch (OVS) / OVN**: Matches packets against OpenFlow megaflows cached in the Linux kernel (`openvswitch.ko`). On cache miss, the first packet of a flow is sent upcall to `ovs-vswitchd` in user space, which computes the OpenFlow pipeline result and installs a wildcarded megaflow in the kernel. OVS excels at complex L2/L3 multi-tenant pipelines (OVN logical switches, routers, distributed NAT, and Geneve metadata), though heavy connection churn can stress upcall queues.
- **eBPF (`tc` / `XDP`)**: Attaches verified bytecode programs directly to NIC driver RX rings (`XDP`) or traffic-control hooks (`tc`/`tcx`), bypassing the Linux bridge and `iptables` conntrack entirely. Projects like Cilium replace `kube-proxy` and overlay bridges with eBPF hash maps (`bpf_map`) for O(1) service load balancing, identity-based network policy, and Geneve/VXLAN encapsulation.

```bash
# Inspect OVS bridges, ports, and kernel megaflows (on an OVS host)
sudo ovs-vsctl show
sudo ovs-appctl dpctl/dump-flows

# Inspect attached eBPF tc/XDP programs on a host interface (on an eBPF/Cilium host)
sudo bpftool net list
```

> [!WARNING]
> **Checksum offloading and tunnel MTU**: Virtual interfaces (`veth`, `tap`) default to hardware checksum offloading (`tx-checksumming` on), leaving inner checksums incomplete until the physical NIC transmits the packet. When a software tunnel or eBPF program encapsulates a packet without recalculating or propagating `CHECKSUM_PARTIAL`, receivers silently drop packets with bad TCP/UDP checksums. Always verify `ethtool -k <iface>` and clamp inner MTU by at least 50 bytes (VXLAN) or 58+ bytes (Geneve with options) below the physical underlay MTU.
