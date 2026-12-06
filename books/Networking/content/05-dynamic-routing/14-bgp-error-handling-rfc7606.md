---
title: 'BGP Error Handling: RFC 7606, Treat-as-Withdraw and Session-Killing UPDATEs'
---

# BGP Error Handling: RFC 7606, Treat-as-Withdraw and Session-Killing UPDATEs

Under the original BGP-4 specification (RFC 4271), almost any syntactic or semantic error in a received `UPDATE` message triggered a `NOTIFICATION` (`3/x`, Update Message Error) and tore down the entire TCP session. In internet-scale routing, a single malformed path attribute originated by a distant AS could propagate across transit providers and reset thousands of peering sessions simultaneously—a cascading failure pattern observed repeatedly before 2015. **RFC 7606** (Revised Error Handling for BGP UPDATE Messages) replaces indiscriminate session resets with scoped, per-prefix recovery strategies.

## Why Session Resets Were Catastrophic

A BGP `UPDATE` message carries reachability information (`NLRI` and `MP_REACH_NLRI`) alongside a list of path attributes (`ORIGIN`, `AS_PATH`, `NEXT_HOP`, `AGGREGATOR`, `COMMUNITY`, `EXTENDED_COMMUNITIES`, `LARGE_COMMUNITY`, etc.). Under RFC 4271:

- If a router received an unknown transitive attribute that was malformed, or an attribute with an invalid length or duplicate type code, it had to send `NOTIFICATION` and close the TCP connection.
- Because the corrupted `UPDATE` was often propagated by route reflectors or transit peers that did not inspect every optional transitive attribute, the bug acted like a routing worm: every downstream router running stricter parser logic reset its session when the `UPDATE` arrived, triggering massive route churn and BGP reconvergence storms.

RFC 7606 constrains `NOTIFICATION` session resets strictly to cases where the **message framing or NLRI boundaries themselves cannot be parsed**, meaning the receiver can no longer identify which prefixes the `UPDATE` refers to.

## The Four RFC 7606 Actions

RFC 7606 defines four graduated responses when an `UPDATE` error is detected:

1. **Attribute Discard**: Drop only the malformed optional transitive attribute while accepting the rest of the `UPDATE` and its routes. Used when the attribute is non-essential for loop prevention or reachability (for example, a malformed `AGGREGATOR` or `ATOMIC_AGGREGATE`, or an unrecognized optional transitive attribute with invalid flags).
2. **Treat-as-Withdraw**: Treat every reachable prefix in the `UPDATE` (`NLRI` and `MP_REACH_NLRI`) as if it were explicitly withdrawn. The BGP session stays UP, all other prefixes on the peer remain untouched, and the affected prefix is removed from the Adj-RIB-In.
3. **AFI/SAFI Disable**: If the error is confined to a specific `MP_REACH_NLRI` or `MP_UNREACH_NLRI` family and the NLRI for that family cannot be parsed, tear down *only* that address family while keeping other negotiated AFI/SAFIs (e.g., IPv4 unicast or EVPN) active.
4. **Session Reset (`NOTIFICATION`)**: Reserved strictly for framing errors where the parser cannot determine the boundaries of the `UPDATE` message or extract the NLRIs—for example, `Withdrawn Routes Length + Total Path Attribute Length + 23 > Message Length`, or a malformed `MP_REACH_NLRI` length field where NLRI parsing is impossible.

> [!IMPORTANT]
> **Treat-as-withdraw** requires the router to still be able to parse the `NLRI` and `MP_REACH_NLRI` fields reliably. If the length fields of the `UPDATE` itself are corrupted such that the `NLRI` offset cannot be computed, RFC 7606 mandates a `Session Reset` because failing to withdraw an unparseable prefix leaves phantom stale reachability in the RIB.

## Attribute-by-Attribute Error Handling Rules

Modern BGP implementations (FRRouting, BIRD 2.x, Cisco IOS-XR, Arista EOS, Junos) implement RFC 7606 per-attribute rules:

| Path Attribute | Type Code | Condition | RFC 7606 Action |
| :--- | :--- | :--- | :--- |
| `ORIGIN` | 1 | Missing, invalid value (>2), or length != 1 | Treat-as-withdraw |
| `AS_PATH` | 2 | Missing on eBGP/iBGP, malformed segment length, or invalid `AS_SET`/`AS_SEQUENCE` | Treat-as-withdraw |
| `NEXT_HOP` | 3 | Missing (when IPv4 NLRI present), length != 4, or syntactically invalid (e.g., `0.0.0.0`, multicast, loopback) | Treat-as-withdraw |
| `MULTI_EXIT_DISC` (MED) | 4 | Length != 4 | Treat-as-withdraw |
| `LOCAL_PREF` | 5 | Length != 4 (on iBGP); ignored on eBGP | Treat-as-withdraw |
| `ATOMIC_AGGREGATE` | 6 | Length != 0 | Attribute discard |
| `AGGREGATOR` | 7 | Length != 6 (2-byte AS) and != 8 (4-byte AS) | Attribute discard |
| `COMMUNITIES` | 8 | Length not a multiple of 4 | Treat-as-withdraw |
| `ORIGINATOR_ID` | 9 | Length != 4 | Treat-as-withdraw |
| `CLUSTER_LIST` | 10 | Length not a multiple of 4 | Treat-as-withdraw |
| `MP_REACH_NLRI` | 14 | Unparseable attribute length or AFI/SAFI framing error | Session reset (or AFI/SAFI disable) |
| `MP_UNREACH_NLRI` | 15 | Unparseable attribute length | Session reset (or AFI/SAFI disable) |
| `EXTENDED_COMMUNITIES` | 16 | Length not a multiple of 8 | Treat-as-withdraw |
| `LARGE_COMMUNITIES` | 32 | Length not a multiple of 12 | Treat-as-withdraw |
| Duplicate Attribute | Any | Same attribute type appears more than once (except `MP_REACH`/`MP_UNREACH` in specific contexts) | Keep first (or treat-as-withdraw per attribute; never reset) |

> [!WARNING]
> **Syntactic vs. Semantic `NEXT_HOP` errors**: If a peer sends an `UPDATE` with `NEXT_HOP` set to `127.0.0.1` or `224.0.0.1`, it is invalid and triggers **Treat-as-withdraw**. However, if the `NEXT_HOP` is syntactically valid unicast IPv4 (e.g., `198.51.100.99`) that simply happens to be unreachable in the IGP, that is *not* an RFC 7606 error—the route is stored in Adj-RIB-In as unresolvable and ignored during best-path selection.

## Verifying and Testing RFC 7606 Behavior

In FRRouting, RFC 7606 enhanced error handling is enabled by default in modern releases. You can inspect counters for malformed updates and verify that sessions stay up when a peer sends a corrupted attribute.

### Inspecting Error Counters in FRR

```bash
vtysh -c "show bgp neighbors 192.0.2.2" | grep -E "Notification|Malformed|Treat-as-withdraw|Discard"
```

When a peer sends a malformed `LARGE_COMMUNITIES` attribute (e.g., 10 bytes instead of a multiple of 12), FRR logs the treat-as-withdraw event without dropping the TCP socket:

```text
%BGP-4-MALFORMED_ATTR: Peer 192.0.2.2: Malformed attribute Large Community (32), treating as withdraw
```

### Simulating a Malformed UPDATE with ExaBGP or Scapy

In a controlled lab environment (never on production peering), you can test your router's RFC 7606 compliance by injecting a malformed optional transitive attribute or a truncated `COMMUNITIES` attribute using Python and raw sockets or ExaBGP, then verifying that:

1. The BGP session remains in `Established` state.
2. The specific prefix carried in the malformed `UPDATE` is withdrawn from `show bgp ipv4 unicast`.
3. Existing valid prefixes from the same peer remain installed in the RIB and FIB.

```python
import struct

def build_malformed_community_attr() -> bytes:
    """Build a BGP COMMUNITIES (type 8) attribute with invalid length 5 (not % 4)."""
    flags = 0xC0  # Optional (0x80) + Transitive (0x40)
    type_code = 8
    length = 5    # Invalid: standard communities must be a multiple of 4 bytes
    payload = b"\xff\xff\x00\x00\x01"
    return struct.pack("!BBB", flags, type_code, length) + payload
```

## Operational Best Practices

- **Log and Alert on Treat-as-Withdraw**: Because RFC 7606 keeps the session up, silent treat-as-withdraw events can hide a misbehaving peer or buggy route server that is dropping specific customer prefixes. Always ship BGP `%BGP-4-MALFORMED_ATTR` or `treat-as-withdraw` syslog events to your observability pipeline.
- **Scrub Unknown Optional Transitive Attributes at Edge**: While RFC 7606 protects your own routers from crashing, you should still avoid propagating corrupted optional transitive attributes downstream. Keep your NOS patched, as parser bugs in newly standardized attributes (such as BGP-LS or EVPN extended communities) still occasionally cause edge cases.
- **Pair with Graceful Restart**: For the rare framing errors that *do* still require a `Session Reset`, pairing RFC 7606 with [Graceful Restart Notification (RFC 8538)](13-bgp-graceful-restart-llgr-gshut.md) minimizes data-plane disruption while the session re-establishes.
