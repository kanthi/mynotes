# BGP Large Communities and ADD-PATH

Standard 32-bit BGP communities (`RFC 1997`) break down in networks using 32-bit Autonomous System Numbers (`RFC 6793`) because a 4-byte ASN cannot fit in the 16-bit upper half of an `AA:NN` community. Meanwhile, standard BGP Route Reflectors (`RFC 4456`) advertise only a single best path per prefix, hiding backup paths from clients and causing suboptimal routing, slow failover, and persistent forwarding loops. **BGP Large Communities (RFC 8092)** and **ADD-PATH (RFC 7911)** solve these two orthogonal scaling bottlenecks.

![BGP Route Reflector single-path hiding versus RFC 7911 ADD-PATH multi-path advertisement](../../images/diagram-bgp-add-path-vs-rr.svg)

## BGP Large Communities (RFC 8092)

A BGP Large Community is a 12-byte (96-bit) optional transitive path attribute (Attribute Type Code `32`) formatted as three 32-bit unsigned integers separated by colons:

```text
Global Administrator : Local Data Part 1 : Local Data Part 2
     (4 bytes)       :     (4 bytes)     :     (4 bytes)
   e.g., 4200000100  :        100        :        200
```

### Why Extended Communities Were Not Enough

Before RFC 8092, operators attempted to use 64-bit Extended Communities (`RFC 4360`) for 4-byte ASNs. However, Extended Communities only allocate 4 bytes to the Global Administrator and 2 bytes to Local Administrator (or vice versa), leaving no clean, uniform way to encode `ASN:Action:Target`—for example, "In AS `4200000100`, do not advertise (`0`) to peer AS `4200000200`". Large Communities give both the originating AS and the target/parameter full 32-bit fields.

### Production Naming Convention

A widely adopted 2025–2026 convention splits the three fields into **Origin/Owner ASN**, **Function/Category**, and **Value/Target**:

| Large Community | Meaning |
| :--- | :--- |
| `65001:1:100` | Informational: learned at PoP/Region `100` |
| `65001:10:0` | Action: set `LOCAL_PREF` to `80` (customer backup) |
| `65001:20:4200000200` | Action: prepend 1x to peer AS `4200000200` |
| `65001:666:0` | Action: Remotely Triggered Blackhole (RTBH) |
| `65001:0:4200000200` | Action: do not export to peer AS `4200000200` |

### FRRouting Large Community Policy Example

FRR supports `large-community-list` natively in route-maps:

```text
bgp large-community-list standard LC-PREPEND-PEER permit 65001:20:4200000200
bgp large-community-list standard LC-NO-EXPORT-PEER permit 65001:0:4200000200
!
route-map TO-PEER-4200000200 deny 10
 match large-community LC-NO-EXPORT-PEER
!
route-map TO-PEER-4200000200 permit 20
 match large-community LC-PREPEND-PEER
 set as-path prepend 65001
!
route-map TO-PEER-4200000200 permit 30
```

> [!TIP]
> Strip your internal informational Large Communities (`65001:1:*`) on outbound eBGP sessions, and **strip all incoming `65001:*:*` communities** on inbound eBGP sessions from untrusted peers so external networks cannot spoof your internal traffic-engineering tags.

## The Route Reflector Path-Hiding Problem

In a standard iBGP mesh with a [Route Reflector](07-bgp-route-reflectors.md), the RR runs BGP best-path selection on all received paths and reflects **only the single best path** to its clients. This creates three severe failure modes:

1. **Slow Failover**: If the single reflected best path fails, clients have no backup path in their Adj-RIB-In. They must wait for the RR to detect the failure, re-run best-path selection, and push a new `UPDATE`—adding seconds of blackholing.
2. **Suboptimal Routing (Hot-Potato Violation)**: An RR in Region A may pick Exit 1 because Exit 1 is closer in IGP cost to the RR, even though a client in Region B is much closer to Exit 2. Because the RR hides Exit 2, the client in Region B hairpins traffic across the backbone to Region A.
3. **BGP Oscillation / MED Loops**: When `ALWAYS-COMPARE-MED` is off or deterministic MED interacts with IGP metrics across multiple RRs, hiding non-best paths can cause persistent route oscillation.

## ADD-PATH (RFC 7911)

**ADD-PATH** allows a BGP speaker to advertise **multiple paths for the same NLRI** over a single BGP session by prepending a 4-byte **Path Identifier** to each prefix in the `NLRI` (and `MP_REACH_NLRI` / `MP_UNREACH_NLRI`) encoding.

```text
Standard NLRI:  [ Length (1B) | Prefix (0..4B) ]
ADD-PATH NLRI:  [ Path ID (4B) | Length (1B) | Prefix (0..4B) ]
```

Because each path carries a unique `(Path ID, Prefix)` tuple, advertising a new backup path does not implicitly overwrite the primary path, and withdrawing `Path ID 2` removes only that specific path without affecting `Path ID 1`.

### Capability Negotiation (Capability Code 69)

ADD-PATH is negotiated per AFI/SAFI using BGP Capability Code `69` with a `Send/Receive` bitmask:
- `Receive` (`1`): Speaker can parse incoming 4-byte Path IDs.
- `Send` (`2`): Speaker will transmit 4-byte Path IDs.
- `Send/Receive` (`3`): Bidirectional ADD-PATH.

> [!CAUTION]
> **Encoding mismatch risk**: Both peers *must* agree on ADD-PATH capability for an AFI/SAFI during `OPEN` negotiation. If one side sends Path IDs when the other did not negotiate `Receive`, the receiving parser misinterprets the 4-byte Path ID as a prefix length and immediately resets the session with `NOTIFICATION 3/10` (Invalid Network Field).

### Path Selection Modes for ADD-PATH

Advertising *every* path (`all-paths`) across a large internet table multiplies RR memory and update churn by the number of exits (e.g., 1M prefixes × 6 exits = 6M paths). In production, choose one of two bounded modes:

- **`all-paths`** (or `send all`): Reflects all paths. Appropriate for internal fabrics, EVPN, or small-to-medium prefixes (<100k routes) where maximum diversity is needed.
- **`tx-addpath` with `best-per-as` / `n-paths`** (e.g., `advertise-best-n 2` or `best-external`): Advertises the best path plus 1–2 diverse backup paths (ideally with distinct `NEXT_HOP` or `ORIGINATOR_ID` values) to enable **BGP PIC Edge** (Prefix Independent Convergence) without exploding client RIB memory.

### FRRouting ADD-PATH Configuration

On the Route Reflector (`65001`), enable ADD-PATH `tx` (or `all`) toward clients and `rx` from edge routers:

```text
router bgp 65001
 bgp router-id 10.0.0.1
 ! Edge routers send multiple paths to RR; RR sends best-2 to clients
 neighbor 10.0.0.11 remote-as 65001
 neighbor 10.0.0.11 update-source lo
 neighbor 10.0.0.12 remote-as 65001
 neighbor 10.0.0.12 update-source lo
 !
 address-family ipv4 unicast
  neighbor 10.0.0.11 route-reflector-client
  neighbor 10.0.0.11 addpath-tx-bestpath-per-AS
  neighbor 10.0.0.12 route-reflector-client
  neighbor 10.0.0.12 addpath-tx-bestpath-per-AS
 exit-address-family
```

On the RR clients (`10.0.0.11` and `10.0.0.12`), enable `ebgp` or `ibgp` multipath and accept ADD-PATH from the RR:

```text
router bgp 65001
 address-family ipv4 unicast
  maximum-paths ibgp 4
  ! FRR accepts ADD-PATH receive by default when capability is negotiated;
  ! explicitly verify with: show bgp ipv4 unicast neighbor 10.0.0.1
 exit-address-family
```

Verify multiple Path IDs are present in the client's Adj-RIB-In and FIB:

```bash
vtysh -c "show bgp ipv4 unicast 203.0.113.0/24"
ip route show 203.0.113.0/24
```

You should see two or more distinct `next-hop` entries with different `addpath-id` values in `show bgp`, and an ECMP or backup nexthop group in the Linux kernel FIB.
