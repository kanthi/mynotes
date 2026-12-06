---
title: 'IPsec by Hand: ESP with ip xfrm, and What IKEv2 Automates'
---

# IPsec by Hand: ESP with ip xfrm, and What IKEv2 Automates

IPsec is not a single monolithic protocol; it is a **split-plane architecture** consisting of:

1. **The kernel data plane (XFRM)**: A stateless-per-packet transformation engine inside the Linux kernel that encrypts, authenticates, encapsulates, and decapsulates packets using **ESP (Encapsulating Security Payload, IP protocol 50)** or **AH (Authentication Header, IP protocol 51)**.
2. **The user-space control plane (IKEv2)**: A daemon such as `strongSwan` (`charon`) or `libreswan` (`pluto`) that authenticates peers, negotiates cryptographic suites, rotates session keys before replay counters wrap, and programs the kernel's XFRM tables over Netlink.

Building a static ESP tunnel by hand with `ip xfrm` strips away the magic of `swanctl.conf` and exposes the exact kernel primitives that IKEv2 automates.

## The Two XFRM Tables: SAD and SPD

The Linux kernel stores IPsec state in two distinct tables:

- **Security Association Database (`ip xfrm state`)**: Holds the cryptographic keys, algorithms, **Security Parameter Index (SPI)**, mode (`tunnel` or `transport`), and replay window for a *unidirectional* encrypted stream. Because ESP is unidirectional, a bidirectional tunnel requires at least **two** Security Associations (SAs): one outbound, one inbound.
- **Security Policy Database (`ip xfrm policy`)**: Defines *which* packets (matched by source/destination prefix, protocol, and port) must be encrypted (`dir out`), decrypted (`dir in`), or forwarded after decryption (`dir fwd`), and links them to an SA template.

```text
Outbound Packet Flow:
  Plaintext IP -> Routing Lookup -> XFRM Policy (dir out) -> XFRM State (SPI, AEAD key) -> ESP Packet (proto 50)

Inbound Packet Flow:
  ESP Packet (proto 50) -> XFRM State Lookup (Dst IP + Proto 50 + SPI) -> Decrypt & Verify ICV -> XFRM Policy Check (dir in/fwd) -> Plaintext IP
```

> [!IMPORTANT]
> On Linux routers forwarding traffic between two LANs (rather than terminating traffic on the router itself), you need **both** `dir in` and `dir fwd` policies for inbound decrypted traffic, or only `dir fwd` if the router is purely forwarding. Missing `dir fwd` is one of the most common reasons a hand-built or misconfigured IPsec tunnel decrypts packets (counter increments) and then silently drops them.

## Lab: Static AES-GCM ESP Tunnel with `ip xfrm`

The script below creates two Linux network namespaces (`ns-left` and `ns-right`) connected via an underlay `198.51.100.0/30` link and establishes a bidirectional **IPsec ESP tunnel** using `rfc4106(gcm(aes))` (AES-256-GCM) with **no IKEv2 daemon**.

> [!WARNING]
> Static keys in `ip xfrm` have **no forward secrecy** and **no automatic rekeying**. Never use static `ip xfrm` keys in production; use this exclusively for understanding kernel mechanics, debugging, or unit-testing XFRM offload.

```bash
#!/usr/bin/env bash
set -euo pipefail

cleanup() {
  ip netns del ns-left 2>/dev/null || true
  ip netns del ns-right 2>/dev/null || true
}
trap cleanup EXIT

ip netns add ns-left
ip netns add ns-right

# Underlay link: 198.51.100.1/30 <-> 198.51.100.2/30
ip link add veth-l type veth peer name veth-r
ip link set veth-l netns ns-left
ip link set veth-r netns ns-right

ip -n ns-left addr add 198.51.100.1/30 dev veth-l
ip -n ns-left link set veth-l up
ip -n ns-left link set lo up

ip -n ns-right addr add 198.51.100.2/30 dev veth-r
ip -n ns-right link set veth-r up
ip -n ns-right link set lo up

# Overlay loopback addresses to protect: 10.1.0.1/32 <-> 10.2.0.1/32
ip -n ns-left addr add 10.1.0.1/32 dev lo
ip -n ns-right addr add 10.2.0.1/32 dev lo

# Routes so kernel finds an outbound interface before XFRM policy match
ip -n ns-left route add 10.2.0.1/32 via 198.51.100.2 dev veth-l src 10.1.0.1
ip -n ns-right route add 10.1.0.1/32 via 198.51.100.1 dev veth-r src 10.2.0.1

# 256-bit AES key (32 bytes = 64 hex) + 4-byte salt (8 hex) = 72 hex chars for rfc4106
KEY_L2R="0x$(openssl rand -hex 36)"
KEY_R2L="0x$(openssl rand -hex 36)"
SPI_L2R="0x1001"
SPI_R2L="0x1002"

# --- Program XFRM State (SAD) on ns-left ---
ip -n ns-left xfrm state add src 198.51.100.1 dst 198.51.100.2 \
  proto esp spi "$SPI_L2R" reqid 1 mode tunnel \
  aead 'rfc4106(gcm(aes))' "$KEY_L2R" 128 \
  replay-window 32

ip -n ns-left xfrm state add src 198.51.100.2 dst 198.51.100.1 \
  proto esp spi "$SPI_R2L" reqid 1 mode tunnel \
  aead 'rfc4106(gcm(aes))' "$KEY_R2L" 128 \
  replay-window 32

# --- Program XFRM State (SAD) on ns-right ---
ip -n ns-right xfrm state add src 198.51.100.1 dst 198.51.100.2 \
  proto esp spi "$SPI_L2R" reqid 1 mode tunnel \
  aead 'rfc4106(gcm(aes))' "$KEY_L2R" 128 \
  replay-window 32

ip -n ns-right xfrm state add src 198.51.100.2 dst 198.51.100.1 \
  proto esp spi "$SPI_R2L" reqid 1 mode tunnel \
  aead 'rfc4106(gcm(aes))' "$KEY_R2L" 128 \
  replay-window 32

# --- Program XFRM Policy (SPD) on ns-left ---
ip -n ns-left xfrm policy add src 10.1.0.1/32 dst 10.2.0.1/32 dir out \
  tmpl src 198.51.100.1 dst 198.51.100.2 proto esp reqid 1 mode tunnel

ip -n ns-left xfrm policy add src 10.2.0.1/32 dst 10.1.0.1/32 dir in \
  tmpl src 198.51.100.2 dst 198.51.100.1 proto esp reqid 1 mode tunnel

# --- Program XFRM Policy (SPD) on ns-right ---
ip -n ns-right xfrm policy add src 10.2.0.1/32 dst 10.1.0.1/32 dir out \
  tmpl src 198.51.100.2 dst 198.51.100.1 proto esp reqid 1 mode tunnel

ip -n ns-right xfrm policy add src 10.1.0.1/32 dst 10.2.0.1/32 dir in \
  tmpl src 198.51.100.1 dst 198.51.100.2 proto esp reqid 1 mode tunnel

# Verify: capture ESP packets on veth-l while pinging 10.2.0.1 from 10.1.0.1
ip netns exec ns-left tcpdump -ni veth-l -c 2 esp &
PID=$!
sleep 0.5
ip netns exec ns-left ping -c 1 -I 10.1.0.1 10.2.0.1
wait $PID

echo "--- XFRM State Byte/Packet Counters (ns-left) ---"
ip -n ns-left -s xfrm state
```

Look closely at two details in this lab:
- **`rfc4106(gcm(aes))` key length**: AES-256-GCM in IPsec (RFC 4106) requires a 256-bit encryption key **plus** a 32-bit (4-byte) salt = 288 bits (36 bytes = 72 hex characters), and a 128-bit Integrity Check Value (ICV).
- **`replay-window 32`**: Enables anti-replay sequence number tracking. Without a replay window, an attacker could capture and re-inject valid ESP packets.

## What IKEv2 Automates

Running `ip xfrm` manually shows how fragile static tunnels are. **IKEv2 (RFC 7296)** runs over UDP/500 (and UDP/4500 when NAT-T is active) to automate everything missing from a manual setup:

1. **Mutual Authentication**: Verifies peer identity via X.509 certificates, EAP, or high-entropy Pre-Shared Keys (PSK) before installing any kernel state.
2. **Ephemeral Key Exchange (PFS)**: Runs Diffie-Hellman (e.g., `curve25519` / `ecp384`) to derive fresh session keys, ensuring **Perfect Forward Secrecy**—compromising long-term identity keys later does not decrypt past captures.
3. **Automatic Rekeying**: Before an SA's byte limit or lifetime expires (or before the 32-bit ESP sequence number wraps at $2^{32}$ packets), IKEv2 negotiates a new Child SA with fresh SPIs, installs it alongside the old SA (make-before-break), and deletes the expired SA cleanly.
4. **NAT Traversal (NAT-T)**: Detects NAT along the path during `IKE_SA_INIT` and automatically switches ESP from raw IP protocol 50 to **UDP/4500 encapsulation** (`encap espinudp 4500 4500 0.0.0.0` in `ip xfrm state`), sending periodic 1-byte NAT keepalives.
5. **Dead Peer Detection (DPD)**: Sends liveness probes during idle periods and tears down stale SAs if the peer disappears, triggering failover or route withdrawal.

## Kernel Debugging: `XfrmIn*` and `XfrmOut*` Counters

When an IPsec tunnel drops packets, `ip -s xfrm state` only shows successful matches. To find *why* the kernel rejected a packet, inspect `/proc/net/xfrm_stat` (or `nstat -az Xfrm*`):

```bash
nstat -az 'Xfrm*'
```

```text
#kernel
XfrmInError                     0                  0.0
XfrmInBufferError               0                  0.0
XfrmInHdrError                  0                  0.0
XfrmInNoStates                  0                  0.0
XfrmInStateProtoError           0                  0.0
XfrmInStateModeError            0                  0.0
XfrmInStateSeqError             0                  0.0
XfrmInStateExpired              0                  0.0
XfrmInStateMismatch             0                  0.0
XfrmInStateInvalid              0                  0.0
XfrmInTmplMismatch              0                  0.0
XfrmInNoPols                    0                  0.0
XfrmInPolBlock                  0                  0.0
XfrmOutNoStates                 0                  0.0
XfrmOutPolBlock                 0                  0.0
```

Common failure counters and their root causes:

- **`XfrmInNoStates`**: An ESP packet arrived, but no SAD entry matched `(dst_ip, proto=esp, spi)`. Usually caused by an asymmetric rekey or a peer sending traffic on an expired SPI.
- **`XfrmInStateProtoError`**: Decryption or ICV authentication failed—wrong key, corrupted packet, or intermediate NAT rewriting payload bytes.
- **`XfrmInStateSeqError`**: Packet arrived outside the anti-replay window (or duplicated). Often triggered by severe packet reordering across ECMP paths or a peer rebooting without rekeying.
- **`XfrmInNoPols` / `XfrmInTmplMismatch`**: Decryption succeeded, but no `dir in` or `dir fwd` SPD policy matched the inner packet's source/destination subnets.
- **`XfrmOutNoStates`**: An outbound packet matched an XFRM policy, but the kernel has no active SA yet (e.g., `acquire` sent to `charon`, or IKEv2 negotiation is stuck).

For scalable multi-subnet routing without managing dozens of static XFRM policy pairs, pair XFRM interfaces with BGP as covered in [Route-Based IPsec: XFRM Interfaces, VTI and eBGP Failover](02h-route-based-ipsec-vti-xfrm-with-bgp.md).
