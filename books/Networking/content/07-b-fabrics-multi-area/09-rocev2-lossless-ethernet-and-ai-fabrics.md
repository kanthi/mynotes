---
title: '09. RoCEv2, Lossless Ethernet, and AI/GPU Fabrics'
---

# RoCEv2, Lossless Ethernet, and AI/GPU Fabrics

Distributed GPU training (`AllReduce`, `AllToAll`, `ReduceScatter`) generates synchronized, multi-hundred-gigabit **elephant flows** where a single dropped packet can trigger RDMA retransmissions that stall thousands of GPUs waiting at a collective barrier. **RoCEv2 (RDMA over Converged Ethernet v2)** delivers InfiniBand-class tail latency over standard Ethernet by combining **ECN/DCQCN** proactive congestion control, **PFC (`802.1Qbb`)** emergency flow control, and **rail-optimized** leaf-spine fabrics.

![RoCEv2 Lossless Ethernet: ECN Marking Before PFC Pause](../../images/diagram-rocev2-pfc-ecn.svg)

## Learning goals

By the end of this chapter you can:

- Explain why kernel TCP + 5-tuple ECMP underperforms on synchronized 400G/800G AI training collectives
- Trace RoCEv2 encapsulation (`Ethernet + IP + UDP/4791 + BTH + Payload + ICRC`) and GPUDirect RDMA memory bypass
- Tune **ECN (`Kmin`/`Kmax`) + DCQCN** to throttle senders *before* **PFC (`XOFF`/`XON`)** pauses ever fire
- Prevent **PFC storms and head-of-line deadlocks** using headroom budgeting and PFC Watchdog
- Design **rail-optimized** leaf-spine topologies and contrast ECMP with per-packet adaptive spraying

## Why Standard TCP + ECMP Struggles on AI Clusters

1. **Kernel & CPU copy overhead:** Traditional sockets copy data through kernel buffers and interrupt CPU cores. With **GPUDirect RDMA**, the NIC DMA engine reads and writes directly between the wire and **GPU HBM memory**, bypassing the host CPU and OS network stack entirely.
2. **Incast synchronization:** During an `AllReduce` or `AllToAll` step, dozens of GPUs finish compute simultaneously and blast bursts toward the same destination NICs, causing instantaneous microsecond-scale queue spikes on shallow-buffer switch ASICs.
3. **ECMP hash polarization:** Standard switches hash flows by 5-tuple (`SrcIP, DstIP, Proto, SrcPort, DstPort`). Two 400 Gbps RDMA Queue Pairs (QPs) that happen to collide on the same spine uplink saturate 100% of one link while leaving parallel uplinks idle. Modern AI Ethernet fabrics solve this with **ARS (Adaptive Routing & Switching)**, **flowlet switching**, or **per-packet spraying** with out-of-order RDMA NIC reassembly (e.g., Spectrum-X and Ultra Ethernet Transport).

## RoCEv2 Packet Structure

Unlike RoCEv1 (which was a non-routable Layer 2 EtherType `0x8915`), **RoCEv2** encapsulates InfiniBand transport headers inside standard UDP/IP so packets traverse routed Clos fabrics:

```text
+---------------+------------+-----------+----------------+--------------+------+
| Ethernet (L2) | IPv4/IPv6  | UDP (4791)| BTH (12 bytes) | RDMA Payload | ICRC |
|  DSCP + 802.1Q|  ECN bits  | SrcPort=  | Opcode, DestQP,| (up to 4 KB  | (4B) |
|  (PCP prio 3) |  ECT(0)/CE | entropy   | AckReq, PSN    |  MTU payload)|      |
+---------------+------------+-----------+----------------+--------------+------+
```

- **UDP Destination Port `4791`:** Identifies RoCEv2 traffic.
- **UDP Source Port:** Set per Queue Pair (or dynamically rotated) to provide entropy for leaf/spine ECMP hashing.
- **DSCP & 802.1Q PCP:** Maps RoCEv2 traffic (commonly `DSCP 26 / AF31` or `CS3`, mapped to traffic class **TC3 / CoS 3**) into a dedicated lossless queue separated from best-effort TCP/management traffic.

## ECN + DCQCN vs. PFC (Priority Flow Control)

Lossless AI Ethernet fabrics rely on a two-layer defense where **ECN/DCQCN does 99% of the work** and **PFC acts strictly as a last-resort safety net**:

| Parameter / Mechanism | Role | Typical Ordering / Behavior |
|---|---|---|
| **WRED / ECN (`Kmin` → `Kmax`)** | Proactive congestion signal | Marks IP ECN `CE=11` probabilistically from `Kmin` (e.g. 15% buffer) up to 100% at `Kmax` (e.g. 50% buffer) |
| **DCQCN CNP (Congestion Notification Packet)** | Closed-loop rate reduction | Receiver NIC immediately sends a high-priority CNP (`DSCP 48 / TC6`) back to sender; sender cuts rate and ramps back up via timers |
| **PFC (`802.1Qbb`) `XOFF` / `XON`** | Hop-by-hop emergency pause | If ingress buffer crosses `XOFF`, switch sends a PFC `PAUSE` frame for priority 3 only; resumes at `XON` |
| **PFC Watchdog** | Deadlock circuit breaker | If a port stays paused for >200–400 ms, watchdog temporarily switches queue to drop mode so the fabric cannot lock up |

### Buffer Headroom Math (`XOFF` Reserve)

When Switch B sends a PFC `PAUSE` frame upstream to Switch A, packets already in flight on the fiber plus packets inside Switch A's pipeline before it stops transmitting still arrive at Switch B. Therefore, Switch B's ingress **PFC headroom** per port must exceed:

$$\text{Headroom} \ge \text{Link Speed} \times (2 \times \text{Fiber Propagation Delay} + \text{Switch TX/RX Pipeline Delay}) + 2 \times \text{Max Frame Size}$$

On a 400G link with 100 m fiber (~500 ns one-way) and 4 KB RoCEv2 MTU, that headroom reserve is roughly 150–250 KB per lossless port—which is why long-haul campus/WAN fiber links cannot safely run PFC without exhausting switch SRAM.

> [!CAUTION]
> Misconfigured PFC without ECN causes **PFC storms, victim-flow starvation, and routing-loop head-of-line deadlocks** that freeze an entire cluster. Always enforce `Kmin < Kmax < XOFF`, put ECN CNPs in a separate strict-priority lossless/lossy-safe queue (`TC6`), and enable **PFC Watchdog** on every switch interface.

## Rail-Optimized Leaf-Spine Topology

In a standard 8-GPU server (8 × 400G/800G NICs), wiring all 8 NICs to the same Top-of-Rack switch wastes spine bandwidth during rank-aligned `AllReduce` collectives. **Rail optimization** wires **GPU `i`** on every server directly to **Rail Leaf `i`**:

- **Intra-rail traffic** (GPU 0 on Server 1 talking to GPU 0 on Server 32) stays **single-hop inside Rail Leaf 0** without ever touching a spine switch.
- **Cross-rail traffic** (e.g., `AllToAll` between GPU 0 and GPU 3 across servers) traverses one leaf-spine-leaf hop (or intra-node NVLink/NVSwitch when on the same server).

## Verification on Linux Hosts and Switches

Check RDMA NIC QoS, ECN/PFC counters, and hardware RoCEv2 statistics on a GPU node:

```bash
# 1. Inspect RoCEv2 RDMA link state and hardware counters (ECN marked, CNP sent/rcvd)
rdma statistic show link mlx5_0/1

# 2. Check Ethernet PFC pause frames sent/received per priority on the NIC
ethtool -S eth0 | grep -E 'prio3_pause|rx_pause|tx_pause|ecn|cnp'

# 3. Verify DSCP-to-PFC trust mode and ECN settings (Mellanox/NVIDIA ConnectX)
mlnx_qos -i eth0
```

On the leaf switch (Arista EOS / SONiC example verification):

```text
show qos interface Ethernet1 counters   ! Confirm ECN marked packets > 0 under load, PFC pause = 0
show priority-flow-control status       ! Confirm PFC enabled only on priority 3 + Watchdog active
```

## Related reading

- [Optics, Switch ASICs, and Lossless AI/ML Fabrics](08-optics-hardware-and-ai-fabrics.md)
- [Optical DWDM, Coherent Optics, and Ultra Ethernet Transport (UET)](10-optical-dwdm-coherent-and-uet.md)
- [ECN and L4S: Explicit Congestion Notification](../06-policy-qos-hardening/06b-ecn-and-l4s.md)
- [Clos Leaf-Spine](01-clos-leaf-spine.md)

## Give accelerator workloads a dedicated data path

SR-IOV can expose virtual functions from a physical NIC to workloads, reducing software switching overhead. RDMA can further reduce latency and CPU use for supported applications, but requires compatible NICs, drivers, firmware, and a loss-managed network. In OpenShift, a network operator can coordinate device discovery and attachment; schedule only onto nodes with the required capabilities and keep a conventional management path for recovery. Validate throughput, loss, and isolation under contention before calling the path production ready. See the [OpenShift SR-IOV and RDMA overview](https://medium.com/lucaberton/openshift-networking-with-sr-iov-and-rdma-nvidia-network-operator-d617062a05cf).
