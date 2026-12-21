---
title: 'Big, Dumb Networks: SRv6 Packet Spraying and MRC in AI Training Fabrics'
---

# Big, Dumb Networks: SRv6 Packet Spraying and MRC in AI Training Fabrics

Modern switch operating systems carry enormous feature sets: QoS, MPLS pseudo-circuits, VPN segmentation, fast failover, several routing planes. AI training networks are moving in the opposite direction. As described in an APNIC Blog post of 14 December 2026, drawing on Mark Handley's IRTF presentation at IETF 127, OpenAI's training fabric strips intelligence out of the switches and puts it in the endpoints. The switches become as simple — as "dumb" — as possible, and the transport protocol does the thinking.

This chapter explains that design, why it suits synchronous GPU training, and why it does not generalise to the Internet. It complements [Clos Leaf-Spine](01-clos-leaf-spine.md), [RoCEv2 and AI/GPU Fabrics](09-rocev2-lossless-ethernet-and-ai-fabrics.md), and [Segment Routing and SRv6](../05-dynamic-routing/06-segment-routing-srv6-ti-lfa.md).

## Why training traffic breaks normal assumptions

Large-model training is synchronous: hundreds of thousands of GPUs exchange data together, and the whole job advances at the speed of the slowest flow. Tail latency, not average latency, decides performance. Traffic also starts all at once at full rate — there is no slow start, no probing for capacity, and no fairness equilibrium between flows as TCP assumes.

A conventional fabric answers with smarter switches. The big, dumb design answers with a dumber fabric and a smarter sender.

## The fabric: multi-plane Clos, static tables

The topology is a two-tier Clos network built as several parallel planes (four or eight). High-radix switches — a 51 Tb/s switch presented as 512 ports of 100 Gb/s — keep the diameter small enough to reach on the order of 131,000 GPUs in one facility with two tiers.

Crucially, there is no routing protocol. The topology is static, so each switch holds a static forwarding table set at commissioning. A switch knows only its neighbours. If the chosen egress link is down, the packet is silently discarded; recovery is somebody else's problem — the sender's.

## Source routing with SRv6

The sender, not the network, chooses the path. Using SRv6, the packet carries a sequence of switch identifiers in its IPv6 destination address: a common prefix plus a vector of up to six 16-bit switch IDs. Each switch looks up the next ID, shifts the vector left by one identifier, and forwards out of the port its static table names.

Because every sender specifies switch-by-switch paths, load balancing becomes an endpoint decision. Each connection is sprayed across hundreds of paths — the post describes 256 active paths per destination, plus 256 backups — spread evenly over the NIC's ports and then over the spine. Millions of end-to-end paths exist in aggregate, and no switch makes an autonomous choice that could concentrate traffic.

## MRC: failure and congestion repair at the transport

Multipath Reliable Connection (MRC), an open transport developed by OpenAI with AMD, Broadcom, Intel, Microsoft, and NVIDIA, runs over this spraying:

- **Packet trimming as a congestion signal**: when an egress queue is congested, the switch strips the payload and forwards only the header. The receiver answers with a NACK, which both triggers selective retransmission and tells the sender that path is congested — distinguishing congestion from outright failure.
- **Path swapping**: on a congestion or loss signal, the sender swaps that path for one from the backup set, paced by round-robin scheduling. Even a poor initial path selection converges to balanced load, and a failed path is abandoned within a couple of round-trip times.
- **Background re-probing**: swapped-out paths are tested again; a recovered path returns to the backup pool.
- **Direct memory placement**: arriving payloads carry their destination memory address, so the NIC can write data straight into GPU memory.

The reported failure story is the design in miniature: a spine switch whose control plane stayed up while its data plane stopped forwarding — the classic case routing protocols cannot see. Senders simply noticed loss on paths through it, mapped those paths out, and the job continued with a small throughput dip. By the time operators rebooted the switch, no traffic used it anyway.

## Limits and open problems

- **Heterogeneous path lengths**: flows with roughly 50-microsecond round trips across the data centre must share switches with rack-local flows at about 8 microseconds. Making those equilibrate fairly still needs operator tuning.
- **Loss moves to the edge**: congestive loss in the network is reported as negligible; most drops happen in the receiving NIC, and memory/PCIe contention inside GPU nodes becomes a first-order concern.
- **Host software today**: the intelligence currently runs in host software; NIC offload is the goal.
- **Topology knowledge is assumed**: strict source routing needs end systems to know the fabric. That is true inside one training facility and false on the open Internet, where no sender knows, or may dictate, the path.

## When to copy this, and when not to

Copy the principle — one place owns each decision, redundancy plus fast endpoint repair beats in-network cleverness — wherever a single operator controls the whole fabric and the workload is homogeneous and synchronous: AI training, tightly coupled HPC, some storage backends.

Do not copy the mechanism into general-purpose networks. Multi-tenant, multi-operator, or unpredictable traffic still needs the routing, QoS, and isolation machinery this design deletes. The lesson is not that networks should be dumb; it is that intelligence should sit in exactly one layer, chosen deliberately.

## Sources

- [Big, dumb networking](https://blog.apnic.net/2026/12/14/big-dumb-networking/), APNIC Blog, 14 December 2026, based on Mark Handley's IRTF presentation at IETF 127 (November 2026).
