---
title: '17. CIDR, Subnetting, and VLSM Step-by-Step'
---

# CIDR, Subnetting, and VLSM Step-by-Step

Variable Length Subnet Masking (VLSM) divides a parent IPv4 block into right-sized subnets of different prefix lengths so each LAN, DMZ, and point-to-point link gets only the addresses it needs—without overlaps and without burning `/24` blocks on 2-host router links.

## The Powers-of-Two Reference Table

Every subnet boundary in IPv4 aligns to a power of two. Memorizing the `/24`–`/32` block sizes makes subnet math instant:

| Prefix | Netmask | Total Addresses | Usable Hosts | Typical Role |
|---|---|---|---|---|
| `/22` | `255.255.252.0` | 1024 | 1022 | Parent site allocation |
| `/23` | `255.255.254.0` | 512 | 510 | Large campus / office VLAN |
| `/24` | `255.255.255.0` | 256 | 254 | Standard server / workstation LAN |
| `/25` | `255.255.255.128` | 128 | 126 | Medium department / app tier |
| `/26` | `255.255.255.192` | 64 | 62 | Small cluster / DMZ |
| `/27` | `255.255.255.224` | 32 | 30 | Management / bastion subnet |
| `/28` | `255.255.255.240` | 16 | 14 | Transit / firewall interconnect |
| `/29` | `255.255.255.248` | 8 | 6 | Small HA VIP + peers |
| `/30` | `255.255.255.252` | 4 | 2 | Legacy point-to-point link |
| `/31` | `255.255.255.254` | 2 | 2 (RFC 3021) | Modern router-to-router point-to-point |
| `/32` | `255.255.255.255` | 1 | 1 | Loopback / host route |

## Step-by-Step VLSM Allocation: Splitting `10.20.0.0/22`

Suppose a site is allocated `10.20.0.0/22` (`10.20.0.0` – `10.20.3.255`, 1024 addresses) and must serve four requirements:
1. **Workstations**: 400 hosts
2. **Servers**: 100 hosts
3. **DMZ**: 25 hosts
4. **Two Router Point-to-Point Links**: 2 hosts each

**Rule 1: Always allocate largest-to-smallest.** Allocating small subnets first fragments the address space and leaves larger blocks unable to align on power-of-two boundaries.

![VLSM Subnetting: Splitting 10.20.0.0/22 Without Wasting Addresses](../../images/diagram-subnetting-cidr-vlsm.svg)

### Step 1: Workstations (400 hosts)
- Smallest power of two $\ge 400 + 2 = 402$ is $512 = 2^9 \implies 32 - 9 = \mathbf{/23}$.
- Assigned block: **`10.20.0.0/23`** (`10.20.0.0` – `10.20.1.255`, usable `.0.1` – `.1.254`, broadcast `10.20.1.255`).
- Next free address: `10.20.2.0`.

### Step 2: Servers (100 hosts)
- Smallest power of two $\ge 100 + 2 = 102$ is $128 = 2^7 \implies 32 - 7 = \mathbf{/25}$.
- Assigned block: **`10.20.2.0/25`** (`10.20.2.0` – `10.20.2.127`, usable `.2.1` – `.2.126`, broadcast `10.20.2.127`).
- Next free address: `10.20.2.128`.

### Step 3: DMZ (25 hosts)
- Smallest power of two $\ge 25 + 2 = 27$ is $32 = 2^5 \implies 32 - 5 = \mathbf{/27}$.
- Assigned block: **`10.20.2.128/27`** (`10.20.2.128` – `10.20.2.159`, usable `.2.129` – `.2.158`, broadcast `10.20.2.159`).
- Next free address: `10.20.2.160`.

### Step 4: Two Point-to-Point Links (2 hosts each)
- Using RFC 3021 `/31` links (2 addresses, no broadcast waste):
  - **Link A**: **`10.20.2.160/31`** (`10.20.2.160` and `10.20.2.161`).
  - **Link B**: **`10.20.2.162/31`** (`10.20.2.162` and `10.20.2.163`).
- Remaining unallocated space: `10.20.2.164` – `10.20.3.255` (348 addresses preserved for future growth, e.g., `10.20.3.0/24` stays completely intact!).

> [!IMPORTANT]
> Notice the **alignment invariant**: a `/25` can only start at `.0` or `.128`; a `/27` can only start at a multiple of `32` (`0, 32, 64, 96, 128, 160, 192, 224`); a `/31` must start at an even number (`0, 2, 4, ...`). Starting a `/25` at `10.20.2.32` is mathematically invalid—its network address truncates back to `10.20.2.0`.

## Verifying VLSM Plans Programmatically

Before pushing a subnet plan to production routers or Terraform/NetBox, validate that no prefixes overlap and every block aligns cleanly:

```python
import ipaddress

parent = ipaddress.IPv4Network("10.20.0.0/22")
allocations = [
    ("Workstations", "10.20.0.0/23"),
    ("Servers",      "10.20.2.0/25"),
    ("DMZ",          "10.20.2.128/27"),
    ("P2P-Link-A",   "10.20.2.160/31"),
    ("P2P-Link-B",   "10.20.2.162/31"),
]

nets = []
for name, cidr in allocations:
    net = ipaddress.IPv4Network(cidr, strict=True)  # strict=True rejects misaligned host bits
    assert net.subnet_of(parent), f"{name} {net} outside {parent}"
    for prev_name, prev_net in nets:
        assert not net.overlaps(prev_net), f"Overlap: {name} ({net}) vs {prev_name} ({prev_net})"
    nets.append((name, net))
    print(f"{name:14s} {str(net):16s} range={net.network_address} - {net.broadcast_address}")
```

## Route Summarization (Supernetting)

In backbone routing (OSPF/BGP), you advertise the **aggregate** `10.20.0.0/22` rather than five separate `/23`–`/31` routes. Summarization shrinks FIB tables and isolates downstream link flaps.

To summarize contiguous blocks, find the longest common binary prefix:
- `10.20.0.0/24` (`00000000` in 3rd octet)
- `10.20.1.0/24` (`00000001` in 3rd octet)
- `10.20.2.0/24` (`00000010` in 3rd octet)
- `10.20.3.0/24` (`00000011` in 3rd octet)

The first 6 bits of the 3rd octet (`000000xx`) are identical across all four `/24`s: $8 + 8 + 6 = 22 \implies \mathbf{10.20.0.0/22}$.

> [!WARNING]
> Always add a **null/blackhole route** (`ip route blackhole 10.20.0.0/22` or `Null0`) on the summarizing router. Without it, traffic destined for unallocated space (`10.20.3.50`) matches the upstream default route and bounces back and forth in a routing loop until TTL expires.

See [IPv4 Addressing and Subnetting](05-ipv4-addressing-and-subnetting.md) for LPM forwarding and multi-homing mechanics.
