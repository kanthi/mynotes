---
title: 'Network Time Security: NTS-KE, Cookies and Authenticated NTP (RFC 8915)'
---

# Network Time Security: NTS-KE, Cookies and Authenticated NTP (RFC 8915)

Classic NTPv4 over UDP port `123` is unauthenticated by default. An on-path attacker—or a rogue Wi-Fi/ISP router—can intercept UDP `123` packets and spoof Stratum-1 replies that shift a victim's clock backward or forward. Shifting a clock backward resurrects expired TLS certificates, revoked CRLs, and stale Kerberos tickets; shifting it forward expires valid certificates, breaks DNSSEC signature validation, and triggers premature cache/session evictions.

Legacy NTP symmetric keys do not scale across the public internet, and NTPv4 Autokey (RFC 5906) suffered from cryptographic flaws and operational complexity. **Network Time Security (NTS, RFC 8915)** solves this by pairing a TLS 1.3 key-exchange handshake with stateless, AEAD-authenticated NTPv4 packets.

## Two-Phase Architecture (RFC 8915)

Running full TLS over every NTP poll would destroy timing accuracy due to TCP head-of-line blocking and handshake latency. Instead, NTS cleanly separates key establishment from time synchronization into two phases:

```text
Phase 1: NTS Key Establishment (NTS-KE) — TCP port 4460 (infrequent)
  [Client] <--- TLS 1.3 (ALPN: ntske/1) ---> [NTS-KE Server]
  Negotiates AEAD cipher + exports C2S/S2C keys
  Server issues 8 encrypted, opaque NTS Cookies

Phase 2: Authenticated NTPv4 — UDP port 123 (every poll)
  [Client] --(NTPv4 + Unique ID EF + NTS Cookie EF + AEAD Tag)--> [NTP Server]
  [Client] <--(NTPv4 + Unique ID EF + Fresh Cookie + AEAD Tag)-- [NTP Server]
```

### Phase 1: NTS Key Establishment (NTS-KE)

1. The client opens a TLS 1.3 connection to the NTS-KE server on **TCP port `4460`** using ALPN `ntske/1`.
2. Inside the TLS tunnel, the client and server exchange binary NTS-KE records:
   - **Next Protocol Negotiation**: `0` (NTPv4).
   - **AEAD Algorithm Negotiation**: Typically `AEAD_AES_SIV_CMAC_256` (RFC 5297, ID `15`), chosen because AES-SIV is nonce-misuse resistant.
   - **Optional NTPv4 Server/Port Negotiation**: Allows the NTS-KE server (e.g., `time.example.com:4460`) to direct the client to a separate NTP UDP endpoint (e.g., `ntp1.example.com:123`).
   - **NTS Cookies**: The server generates **8 opaque cookies** (usually 100+ bytes each) and sends them to the client before closing the TLS connection.
3. Both sides derive two symmetric keys from the TLS 1.3 session using the RFC 5705 TLS Exporter (`EXPORTER-network-time-security`):
   - **`C2S` (Client-to-Server key)**: Used by the client to authenticate requests and by the server to verify them.
   - **`S2C` (Server-to-Client key)**: Used by the server to authenticate responses and by the client to verify them.

### Phase 2: Stateless Authenticated NTPv4

To prevent DDoS state-exhaustion attacks, the NTP UDP server stores **zero per-client state**. Instead, the server wraps `(AEAD_ID, C2S_key, S2C_key)` inside each **NTS Cookie** and encrypts that cookie with its own rotating **master AEAD key** (`K_master`).

On every UDP `123` poll, the client attaches four RFC 8915 Extension Fields (EFs) to a standard 48-byte NTPv4 packet:
1. **`Unique Identifier` (`0x0104`)**: A 32-byte random nonce binding the server's response to this exact request (stopping replay attacks).
2. **`NTS Cookie` (`0x0204`)**: One of the unused cookies from the client's pool. The client **burns** each cookie after one use to prevent passive observers from tracking the client across IP changes (e.g., laptop roaming).
3. **`NTS Cookie Placeholder` (`0x0304`)**: Optional padding EFs if the client needs more than one fresh cookie back (for instance, after packet loss depleted its pool of 8).
4. **`NTS Authenticator and Encrypted Extension Fields` (`0x0404`)**: An AEAD tag (computed with `C2S`) authenticating the entire 48-byte NTP header plus all preceding extension fields.

When the server receives the UDP packet:
1. It decrypts the `NTS Cookie` using `K_master`, recovering `C2S` and `S2C` in memory.
2. It verifies the `0x0404` AEAD tag using `C2S`.
3. It stamps the NTP response, generates **one fresh encrypted cookie** (plus one per placeholder), encrypts the new cookie inside `0x0404` using `S2C`, and sends the UDP reply.

## Production `chrony` Configuration (Client and Server)

`chrony` 4.0+ includes full native RFC 8915 NTS client and server support.

### Hardened NTS Client (`/etc/chrony/chrony.conf`)

```text
# /etc/chrony/chrony.conf (NTS Client)
server time.cloudflare.com iburst nts
server nts.netnod.se iburst nts
server ptbtime1.ptb.de iburst nts
server ntppool1.time.nl iburst nts

# Persist NTS cookies and master/key state across restarts
ntsdumpdir /var/lib/chrony
driftfile /var/lib/chrony/chrony.drift
makestep 1.0 3
rtcsync
```

Verify active NTS sessions, cookie counts, and AEAD algorithms:

```bash
chronyc -N authdata
```

Expected output confirms `Mode: NTS`, `KeyID`, `Type: AEAD_AES_SIV_CMAC_256`, `CAs` / `Cookies: 8`, and `CookieLen`:

```text
Name/IP address             Mode KeyID Type KLen Last Atmp  NAK Cook CLen
=========================================================================
time.cloudflare.com          NTS     1   15  256  34m    0    0    8  104
nts.netnod.se                NTS     1   15  256  34m    0    0    8  104
```

### Internal NTS Server (`/etc/chrony/chrony.conf`)

To serve NTS to an internal fleet using an ACME/PKI certificate:

```text
# /etc/chrony/chrony.conf (NTS Server)
allow 10.0.0.0/8
allow 2001:db8::/32

ntsservercert /etc/letsencrypt/live/ntp.example.internal/fullchain.pem
ntsserverkey /etc/letsencrypt/live/ntp.example.internal/privkey.pem
ntsdumpdir /var/lib/chrony
ntsprocesses 2
```

Ensure `chrony`'s service user (`_chrony` or `chrony`) has read permission on the private key and certificate, and permit both **TCP `4460`** (NTS-KE) and **UDP `123`** (NTPv4) in `nftables`.

## Operational Edge Cases and Failure Modes

### 1. The Chicken-and-Egg TLS Bootstrap Problem

**Symptom**: A headless server (such as a Raspberry Pi without a battery-backed RTC) boots with its clock at `1970-01-01` or `2020-01-01`. When `chronyd` attempts NTS-KE over TLS 1.3, certificate validation fails because the server's X.509 certificate appears "not yet valid" (`NotBefore` is in the future).
**Solutions**:
- **Hardware RTC**: Equip servers with a battery-backed RTC (`rtcsync`) so boot time is within seconds of real time.
- **`nocerttimecheck` (Chrony)**: `nocerttimecheck 1` in `chrony.conf` skips X.509 `NotBefore`/`NotAfter` checks for the first `N` boots/attempts—use cautiously, as it temporarily weakens TLS expiry checks.
- **Trusted Internal Bootstrap**: Pair an authenticated local PTP/hardware clock or initial management-network check with NTS.

### 2. TCP `4460` Blocked While UDP `123` Is Open

**Symptom**: `chronyc sources` shows the NTS server as `?` (unreachable), and `chronyc -N authdata` shows `Cookies: 0` with incrementing `Atmp` (attempts).
**Cause**: Corporate or cloud firewalls allow UDP `123` outbound for legacy NTP but block TCP `4460` outbound for NTS-KE.
**Diagnosis**:
```bash
openssl s_client -connect time.cloudflare.com:4460 -alpn ntske/1
```
If the TCP connection times out, open outbound TCP `4460` alongside UDP `123`.

### 3. Anycast / Load-Balanced NTS Server Key Rotation

**Symptom**: Clients behind an anycast VIP (`ntp.example.com`) repeatedly receive `NTS-NAK` (Crypto-NAK) responses and fall back to frequent TCP `4460` re-handshakes.
**Cause**: Node A issued an NTS Cookie encrypted with Node A's local `K_master`, and the client's subsequent UDP `123` packet landed on Node B, which has a different `K_master` and cannot decrypt Node A's cookie.
**Fix**: Synchronize the NTS key file (`ntsdumpdir` / `nts.keys`) across all anycast/load-balanced NTP servers on a regular rotation schedule (`chronyc dump` / shared secret distribution).

### 4. Cookie Pool Exhaustion Under Packet Loss

**Symptom**: Intermittent `NTS-NAK` or temporary fallback to NTS-KE after a burst of UDP packet loss.
**Cause**: Each client sends one cookie per request and receives one fresh cookie in the reply. If 8 consecutive UDP replies are lost, the client exhausts all 8 cookies and must reconnect to TCP `4460`.
**Fix**: Normal RFC 8915 behavior; ensure TCP `4460` remains reachable so `chronyd` can replenish its 8-cookie pool automatically (with exponential backoff).
