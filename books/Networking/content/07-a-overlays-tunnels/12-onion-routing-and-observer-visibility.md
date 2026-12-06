# Onion Routing and Observer Visibility

Standard encrypted tunnels (WireGuard, IPsec, TLS) protect **payload confidentiality and integrity**, but they do not hide **who is talking to whom**. Any passive observer on the transit path—an ISP, Wi-Fi operator, or autonomous system—sees both the client's source IP and the destination server's IP in plaintext outer headers.

**Onion routing** (implemented in production by **Tor**) separates *identity* from *destination* by building a multi-hop **circuit** of independent relays, wrapping each packet in nested layers of encryption so that **no single relay knows both the client IP and the final destination**.

## Multi-Hop Circuit Construction and Layer Peeling

A standard Tor exit circuit selects three relays from the signed network consensus:

1. **Guard (Entry) Relay**: Knows the client's real IP address, because it accepts the direct TCP/TLS connection from the client, but sees only an encrypted cell destined for the Middle relay.
2. **Middle Relay**: Knows only the Guard's IP and the Exit's IP. It cannot identify either the client or the destination server.
3. **Exit Relay**: Peels the final encryption layer, sees the destination IP/port (and plaintext if the application is not using HTTPS/TLS), and opens the outbound connection—without knowing which client initiated it.

![A client reaches a public HTTPS site through a guard, middle, and exit. The guard observes the client connection and the site observes the exit connection.](../../images/diagram-onion-circuit.svg)

### Telescopic Key Exchange (`ntor`)

The client does not hand all three keys to the Guard at once. Instead, it builds the circuit **telescopically**, one hop at a time, using ephemeral Curve25519 key exchange (`ntor`):

1. Client establishes a TLS connection to the **Guard** and performs an `ntor` handshake to derive shared symmetric key $K_1$.
2. Client sends an `EXTEND2` cell encrypted under $K_1$, asking the Guard to connect to the **Middle** relay and forward the client's `ntor` handshake. The Middle relay responds, and the client derives $K_2$ directly with the Middle relay—the Guard never sees $K_2$.
3. Client sends another `EXTEND2` cell encrypted under $K_1$ then $K_2$ to extend to the **Exit** relay, deriving $K_3$.

All traffic travels in **fixed-size 514-byte cells** (or 512-byte in legacy v3 link protocols) so packet-size analysis cannot trivially distinguish handshake cells from HTTP data cells.

## What Each Observer Can See

Assuming the client visits `https://example.com` over Tor (end-to-end TLS inside the onion circuit):

| Observer | Client IP? | Destination IP / SNI? | Application Payload? |
| :--- | :--- | :--- | :--- |
| **Local ISP / Wi-Fi** | **Yes** | No (sees only Guard IP) | No |
| **Guard Relay** | **Yes** | No (sees only Middle IP) | No |
| **Middle Relay** | No (sees Guard) | No (sees Exit) | No |
| **Exit Relay** | No (sees Middle) | **Yes** (DNS/IP/SNI) | **No** if HTTPS; **Yes** if HTTP |
| **Destination Server** | No (sees Exit IP) | **Yes** (itself) | **Yes** (terminates TLS) |

> [!WARNING]
> **Onion routing does not replace end-to-end TLS.** A malicious Exit relay can inspect, inject, or modify **unencrypted HTTP** traffic, perform SSL-stripping attacks, or log DNS queries. Always verify HTTPS (or use `.onion` services, which are end-to-end authenticated and encrypted).

## Onion Services (`.onion`) and the Rendezvous Protocol

When a user connects to a `.onion` address (v3 Onion Services), **neither the client nor the server leaves the Tor network**, and **no Exit relay is used**. A v3 `.onion` address is literally the base32 encoding of the service's 32-byte Ed25519 public identity key (plus a version byte and checksum), making the address **self-authenticating** without external Certificate Authorities or DNS.

![An introduction passes through the introduction point. Two separate circuits joined at the rendezvous relay carry the resulting application stream in both directions.](../../images/diagram-onion-service-rendezvous.svg)

The 6-step **Rendezvous Protocol** keeps both client IP and server IP hidden:

1. **Service publishes descriptor**: The onion service builds circuits to several **Introduction Points** and uploads a signed descriptor (encrypted with its `.onion` public key) to the Tor **HSDir** (Hidden Service Directory) hash ring.
2. **Client fetches descriptor**: The client hashes the `.onion` address, retrieves the descriptor from the HSDir, and learns the service's Introduction Points.
3. **Client builds Rendezvous circuit**: The client picks a random relay as a **Rendezvous Point (RP)**, builds a 3-hop circuit to it, and sends a one-time `rendezvous_cookie`.
4. **Client sends `INTRODUCE2` cell**: Through a separate circuit to one of the service's Introduction Points, the client sends an encrypted `INTRODUCE2` message containing the Rendezvous Point's address, the `rendezvous_cookie`, and the client's `ntor` handshake half.
5. **Service connects to Rendezvous Point**: The service builds its own 3-hop circuit to the Rendezvous Point and presents the `rendezvous_cookie` plus its `ntor` response.
6. **End-to-end stream**: The Rendezvous Point splices the two 3-hop circuits together (6 hops total). Client and service derive a shared end-to-end session key—not even the Rendezvous Point can decrypt the application stream.

## Verifying and Observing Tor Circuits Locally

You can inspect live Tor circuits and stream attachments on a Linux host running `tor` (with `ControlPort 9051` and `CookieAuthentication 1` enabled in `/etc/tor/torrc`):

```bash
# Query active circuits via Tor's control socket (requires cookie auth or nyx)
sudo -u debian-tor python3 -c '
import socket
with open("/run/tor/control.authcookie", "rb") as f:
    cookie = f.read().hex()
s = socket.create_connection(("127.0.0.1", 9051))
s.sendall(f"AUTHENTICATE {cookie}\r\nGETINFO circuit-status\r\nQUIT\r\n".encode())
print(s.recv(8192).decode())
'
```

Typical output shows 3-hop `BUILT` circuits with relay fingerprints and nicknames, plus `HS_CLIENT_REND` circuits when accessing `.onion` services:

```text
250+circuit-status=
14 BUILT $FINGERPRINT1~GuardRelay,$FINGERPRINT2~MidRelay,$FINGERPRINT3~ExitRelay BUILD_FLAGS=NEED_CAPACITY PURPOSE=GENERAL
18 BUILT $FINGERPRINT1~GuardRelay,$FINGERPRINT4~MidRelay2,$FINGERPRINT5~RendPoint PURPOSE=HS_CLIENT_REND
```

Notice that both circuits start with the **same Guard** (`$FINGERPRINT1~GuardRelay`). Tor pins a persistent Guard for 2–3 months specifically to defend against **predecessor attacks**—if a client picked a fresh random entry relay for every circuit, the probability of eventually picking an attacker-controlled entry *and* exit simultaneously would approach 1 over time.

## Threat Model Limits and Failure Modes

1. **Global Passive Adversary (Timing Correlation)**: Tor is a *low-latency* anonymity network; it does **not** add large artificial delays or cover traffic. An adversary able to observe traffic entering the **Guard** and traffic leaving the **Exit** (or arriving at the destination server) simultaneously can correlate packet bursts and inter-packet timing to deanonymize the flow.
2. **Application-Layer Leaks (DNS / WebRTC / Clock Skew)**: Routing TCP through a local SOCKS5 proxy (`127.0.0.1:9050`) does not protect an application if it resolves hostnames via the host's UDP/53 resolver before connecting. Always use `socks5h://` (remote DNS resolution via Tor) rather than `socks5://`:
   ```bash
   curl --socks5-hostname 127.0.0.1:9050 https://check.torproject.org/api/ip
   ```
3. **Exit Node Blacklisting and Captchas**: Because a small pool of Exit relays originates traffic for millions of users, many CDNs rate-limit or block Exit IPs. `.onion` services bypass Exit relays entirely and avoid this bottleneck.
