---
title: 'WireGuard: Cryptokey Routing and the Pre-Shared Key'
---

# WireGuard: Cryptokey Routing and the Pre-Shared Key

WireGuard eliminates the traditional separation between IPsec Security Associations (SAs), routing tables, and firewall access-control lists for tunnel peers. Instead, it binds a peer's **cryptographic identity** (its Curve25519 public key) directly to a list of **allowed IP prefixes** (`AllowedIPs`). This mechanism—called **cryptokey routing**—performs routing lookup on egress and source-address validation on ingress in a single O(1) / radix-trie step inside the kernel.

## How Cryptokey Routing Works

Every WireGuard interface maintains a single table mapping `PublicKey <-> AllowedIPs` (implemented in the Linux kernel as a longest-prefix-match radix trie). That single table governs both packet transmission and packet reception, but in **opposite directions**:

1. **Outbound (Egress) — Destination IP Lookup**:
   - The Linux kernel routing table selects the `wg0` interface for a packet (e.g., `ip route add 10.20.0.0/16 dev wg0`).
   - Inside `wg0`, WireGuard looks up the packet's **destination IP** in the cryptokey routing table.
   - The longest matching `AllowedIPs` prefix determines **which peer's public key** encrypts the packet and which `Endpoint` UDP IP:port receives it.
   - If no peer's `AllowedIPs` matches the destination IP, the kernel drops the packet immediately with `ENOKEY` / `Required key not available`.

2. **Inbound (Ingress) — Source IP Verification**:
   - A UDP packet arrives on `ListenPort` and is decrypted and authenticated using the matching peer's session key.
   - WireGuard extracts the inner packet's **source IP** and checks whether that source IP falls within *that specific peer's* `AllowedIPs`.
   - If the decrypted source IP does not match that peer's `AllowedIPs`—even if the cryptographic MAC is valid—WireGuard **silently drops the packet**. This prevents a compromised peer from spoofing traffic as another peer or as an internal subnet.

```text
EGRESS:  Inner Dst IP ──▶ Cryptokey Trie ──▶ Selects Peer PublicKey + Endpoint
INGRESS: Peer PublicKey (authenticated) + Inner Src IP ──▶ Must match Peer's AllowedIPs (else drop)
```

> [!IMPORTANT]
> **Two different tables exist on Linux**: `AllowedIPs` inside WireGuard is *not* the kernel routing table (`ip route`). `wg-quick` happens to read `AllowedIPs` and automatically run `ip route add` for each prefix, which blurs the distinction. If you configure WireGuard with `systemd-networkd`, `NetworkManager`, `ip link` + `wg set`, or `Table = off`, you must manage kernel routes separately from `AllowedIPs`.

## The `AllowedIPs` Uniqueness Constraint

Within a single WireGuard interface (`wg0`), an IP prefix in `AllowedIPs` can belong to **at most one peer**:

- **Valid**: Peer A has `10.20.1.0/24` and Peer B has `10.20.2.0/24` on `wg0`.
- **Valid (longest-prefix override)**: Peer A has `10.20.0.0/16` and Peer B has `10.20.1.0/24` on `wg0`; traffic to `10.20.1.5` goes to Peer B.
- **Invalid (silent overwrite)**: Peer A has `10.20.0.0/16` and Peer B *also* has `10.20.0.0/16` on `wg0`. When Peer B is added, the kernel **silently steals** `10.20.0.0/16` from Peer A.

This is why multi-path or BGP-over-WireGuard topologies use **one `wg` interface per peer** (`wg-peer1`, `wg-peer2`) with `AllowedIPs = 0.0.0.0/0, ::/0` on each. Because each interface has only one peer, there is no `AllowedIPs` collision, and the Linux kernel FIB handles ECMP or BGP best-path selection across the interfaces.

## The Pre-Shared Key (PSK) and Post-Quantum Defense

WireGuard's core handshake uses **Noise_IKpsk2** with Curve25519 (X25519) for Diffie-Hellman key exchange, ChaCha20-Poly1305 for AEAD encryption, and BLAKE2s for hashing. Curve25519 provides ~128-bit classical security, but like all elliptic-curve Diffie-Hellman schemes, it is vulnerable to **Shor's algorithm** on a future cryptographically relevant quantum computer—enabling "harvest now, decrypt later" attacks against recorded WireGuard traffic.

Adding an optional 256-bit **Pre-Shared Key (`PresharedKey`)** per peer mixes a symmetric secret directly into the Noise handshake key derivation:

- **Post-Quantum Confidentiality**: Even if an attacker records all encrypted UDP packets today and breaks Curve25519 with a quantum computer in 10 years, they still cannot derive the ChaCha20-Poly1305 session keys without the 256-bit symmetric `PresharedKey` (which retains 128-bit security against Grover's algorithm).
- **Forward Secrecy**: Session keys still rotate every 2 minutes (or $2^{60}$ messages) via ephemeral Curve25519 keys, so compromising a long-term static key does not retroactively decrypt past sessions—and adding a PSK adds an independent symmetric barrier.

### Generating Keys and PSKs Safely

Generate a keypair and a per-peer PSK using `wg` with restrictive `umask` so private keys never touch disk world-readable:

```bash
umask 077
wg genkey | tee private.key | wg pubkey > public.key
wg genpsk > peer1.psk
```

> [!WARNING]
> **Use a unique PSK per peer pair**, never a single shared PSK across an entire fleet. If one peer is compromised and every node shares the same PSK, the post-quantum protection for the entire fleet is lost.

## Inspecting Cryptokey State Live

Check active peers, allowed IPs, endpoint roaming, and handshake timestamps without exposing private keys:

```bash
sudo wg show wg0
```

```text
interface: wg0
  public key: xTIBA5rboUvnH4htodjb6e697QjLERt1NAB4mZqp8Dg=
  private key: (hidden)
  listening port: 51820

peer: 7f4K9mQp2LxV8nR1sT3uW5yZ0aB2cD4eF6gH8iJ0kL=
  preshared key: (hidden)
  endpoint: 198.51.100.20:51820
  allowed ips: 172.16.255.2/31, 10.20.0.0/16
  latest handshake: 14 seconds ago
  transfer: 1.42 GiB received, 984.10 MiB sent
  persistent keepalive: every 25 seconds
```

Notice `preshared key: (hidden)` confirms a PSK is loaded for that peer. If `latest handshake` is missing or older than 3 minutes while traffic is flowing, check UDP reachability, firewall rules, or key/PSK mismatches between the two peers (a mismatched PSK causes the responder to silently drop the initiation packet with zero error log).

## Plan WireGuard beyond the handshake

A functioning WireGuard peer needs a route plan as well as keys. `AllowedIPs` controls both which destinations a peer may send through the tunnel and which peer is selected for a destination; overlapping prefixes therefore affect routing, not just access control. Decide where NAT belongs, whether IPv6 is routed end to end, and how the client behaves when the tunnel is down. If a site has multiple uplinks, consider MTU and endpoint roaming, and keep firewall rules aligned with the prefixes in each peer configuration. The [WireGuard advanced configuration notes](https://sloonz.github.io/posts/wireguard-beyond-basic-configuration/) discuss NAT, IPv6, and dynamic endpoints.
