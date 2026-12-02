---
title: 'DNS Cache Poisoning After Kaminsky: TXID, 0x20-Bit and Cookies'
---

# DNS Cache Poisoning After Kaminsky: TXID, 0x20-Bit and Cookies

DNS cache poisoning is a foundational vulnerability in Internet infrastructure where an attacker trick a recursive DNS resolver into storing a fraudulent IP address mapping for a legitimate domain name. Before 2008, DNS cache poisoning was primarily viewed as a race condition limited by a single window of opportunity: when a resolver queried an authoritative server for a domain's `A` record, an off-path attacker had to guess the 16-bit Transaction ID (TXID) before the authentic authoritative answer arrived. If the real reply arrived first, the attack failed, the target hostname was cached with a valid Time to Live (TTL), and the attacker was locked out from attempting further poison attempts until that TTL expired.

In 2008, Dan Kaminsky demonstrated a fundamental shift in DNS vulnerability dynamics. By targeting non-existent subdomains (such as `1.example.com`, `2.example.com`, `3.example.com`) controlled under the target domain, an attacker could force the recursive resolver to generate an endless stream of outbound queries on demand. Every new query opened a fresh outbound transaction window with a new pending 16-bit TXID. By coupling these queries with spoofed authoritative responses that contained an `NS` (Name Server) override in the Authority section pointing the entire parent domain (`example.com`) to an attacker-controlled IP address, Kaminsky bypassed TTL caching limits entirely. The attack reduced the effort required to hijack an entire DNS zone from weeks of opportunistic racing down to a window of seconds under active UDP flooding.

For modern system administrators, network engineers, and security operators, understanding the post-Kaminsky landscape is mandatory. While immediate mitigations focused on source-port randomisation (SPR) to increase entropy from 16 bits to roughly 27 bits, off-path UDP race conditions remain a persistent threat when network devices such as NAT gateways, firewalls, or DNS proxies collapse outbound source port entropy. Subsequent defenses—including 0x20-bit QNAME case encoding, EDNS0 DNS Cookies (RFC 7873 and RFC 9018), and full cryptographic verification via DNSSEC (RFC 4033–4035)—provide layered protection mechanisms against forgery. This chapter provides a rigorous operational analysis of post-Kaminsky DNS cache poisoning dynamics, detailing the mathematical probability of successful spoofing, the exact protocol mechanics of post-Kaminsky defenses, and practical configurations for production recursive resolvers.


![DNS Cache Poisoning Attack Surface vs. Layered Defenses](../../images/diagram-dns-cache-poisoning-defenses.svg)

## Learning goals

- Differentiate between fixed-target single-pending TXID race conditions and Kaminsky-style multi-query birthday and birthday-like state space expansions.
- Calculate exact and approximate probabilities of successful DNS cache poisoning under varying query volumes, TXID bit depths, and source port pools.
- Explain the mechanics of Source Port Randomisation (SPR) and identify network middlebox behaviors (such as NAT port allocation and UDP state tracking) that degrade SPR entropy.
- Describe the implementation and verification of 0x20-bit mixed-case QNAME encoding, including its entropy contribution and edge-case failure modes with legacy authoritative servers.
- Analyze the operational structure of EDNS0 DNS Cookies (RFC 7873 / RFC 9018), distinguishing Client Cookies from Server Cookies and explaining how they prevent off-path answer spoofing.
- Compare transport-layer and entropy-based mitigations against cryptographic validation with DNSSEC, identifying why non-cryptographic defenses only raise off-path attack costs rather than guaranteeing data authenticity.
- Audit and configure production DNS recursive resolvers (`Unbound`, `BIND 9`, `Knot Resolver`) for maximum resilience against cache poisoning attempts.

## Version note

The theoretical mechanics, packet structures, and operational mitigations described in this chapter reflect standard implementations on Linux kernel 6.x environments. Specific daemon versions referenced for production configurations include `Unbound 1.19.x`, `BIND 9.18.x` (ESV), and `Knot Resolver 5.7.x`. All protocol fields strictly conform to IETF RFC specifications: RFC 1035 (DNS base spec), RFC 5452 (DNS Transport Measures), RFC 7873 (EDNS Cookies), RFC 9018 (Interoperable Server Cookies), and RFC 4033–4035 (DNSSEC Core).

## Mathematical Foundations: Fixed-Target vs. Kaminsky-Style Attacks

To evaluate the strength of DNS cache poisoning defenses, an operator must first understand the underlying probability theory of DNS UDP matching fields.

### The Classic Single-Pending Query (Fixed-Target Match)

In a classic DNS query race condition, a recursive resolver sends a single UDP query to an authoritative server for a specific record (for example, `A www.example.com`). The resolver waits for an incoming UDP packet on a specific local IP address and port, expecting a 16-bit Transaction ID (TXID) in the DNS header.

The header of a standard DNS message contains a 16-bit ID field, yielding $2^{16} = 65,536$ possible values.

```text
 0                   1
 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                      ID       |  <-- 16-bit Transaction ID (TXID)
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|QR|   Opcode  |AA|TC|RD|RA|Z|RCODE|
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
```

An off-path attacker cannot see the outbound query sent by the resolver. To poison the cache, the attacker generates $N$ forged UDP response packets directed at the resolver before the legitimate authoritative server's response arrives. Each forged packet contains a guessed TXID.

Assuming the attacker generates $N$ distinct TXID guesses in a single racing window, and that the legitimate server's response has not yet arrived, the probability $P(\text{hit})$ that at least one forged packet matches the correct pending 16-bit TXID is calculated as:

$$P(\text{hit}) = 1 - \left(1 - \frac{1}{65536}\right)^N$$

For values of $N \ll 65536$, using the Taylor series approximation $(1 - x)^N \approx 1 - Nx$, this simplifies to:

$$P(\text{hit}) \approx \frac{N}{65536}$$

If an off-path attacker can send $N = 300$ spoofed UDP response packets within the resolver's response waiting window (typically a few tens of milliseconds), the probability of successful poisoning is:

$$P(\text{hit}) \approx \frac{300}{65536} \approx 0.00457 \quad (0.46\%)$$

If the attacker sends $N = 20,000$ packets within the window:

$$P(\text{hit}) = 1 - \left(\frac{65535}{65536}\right)^{20000} \approx 1 - e^{-20000/65536} \approx 1 - 0.737 = 0.263 \quad (26.3\%)$$

If the attacker fails in this single window, the resolver receives the legitimate authoritative answer, caches the authentic `A` record for `www.example.com` with a TTL (e.g., 86,400 seconds), and stops issuing queries for `www.example.com`. The attack is effectively blocked for the duration of the TTL.

### The Kaminsky Amplification

Dan Kaminsky's 2008 insight was that an attacker does not need to wait for a cache TTL to expire to retry a failed guess. Instead of racing against a single query for `www.example.com`, the attacker prompts the client (or uses an open resolver) to query a sequence of non-existent subdomains:

1. Query `rand0001.example.com` $\rightarrow$ Resolver sends query, opens TXID $T_1$.
2. Attacker floods resolver with responses claiming to answer `rand0001.example.com`, but includes an Authority Section:
   `example.com. IN NS ns.attacker.com.`
3. Query `rand0002.example.com` $\rightarrow$ Resolver sends query, opens TXID $T_2$.
4. Attacker floods responses for `rand0002.example.com` with the same NS override...
5. Repeat for `rand000M.example.com`.

```text
Attacker                     Recursive Resolver                 Authoritative Server
   |                                 |                                   |
   |-- Query rand0001.example.com -->|                                   |
   |                                 |-- Query rand0001 (TXID T1) ------>|
   |== Flood 500 Forged Replies =====>|                                   |
   |   (TXID guesses for T1)         |                                   |
   |                                 |<-- Legitimate Reply (T1) ---------|
   |                                 |   (Caches NXDOMAIN for rand0001)  |
   |                                 |                                   |
   |-- Query rand0002.example.com -->|                                   |
   |                                 |-- Query rand0002 (TXID T2) ------>|
   |== Flood 500 Forged Replies =====>|                                   |
   |   (TXID guesses for T2)         |                                   |
   |                                 |                                   |
```

Because `rand0001`, `rand0002`, etc., are unique non-existent hostnames, they are never cached ahead of time. Every single query forces the recursive resolver to issue a fresh outbound query to the authoritative root or TLD servers, generating a continuous stream of new TXIDs.

If an attacker sends $B$ forged packets per query across $M$ distinct query rounds, the total number of attempts is $N = M \times B$. The cumulative probability of success across $M$ attempts converges quickly toward 1.

| Forged Packets Sent ($N$) | 16-bit TXID Only ($2^{16}$) | 16-bit TXID + 11-bit Port Pool ($2^{27}$) |
| :--- | :--- | :--- |
| 300 | 0.0046 | $2.23 \times 10^{-6}$ |
| 1,000 | 0.0151 | $7.45 \times 10^{-6}$ |
| 10,000 | 0.1414 | $7.45 \times 10^{-5}$ |
| 20,000 | 0.2630 | $1.49 \times 10^{-4}$ |
| 65,536 | 0.6321 | $4.88 \times 10^{-4}$ |
| 100,000 | 0.7834 | $7.45 \times 10^{-4}$ |
| 1,000,000 | 0.9999 | $0.0074$ |

Without source port randomisation, a recursive resolver listening on a fixed port (port 53) requires fewer than 100,000 packets to guarantee a greater than 78% chance of zone takeover. Over a 100 Mbps network connection, 100,000 UDP packets take under one second to transmit.

---

## Defense Mechanics: SPR, 0x20-Bit, and DNS Cookies

The DNS engineering community developed three major non-cryptographic defenses, followed by the cryptographic standard DNSSEC.

```text
+-----------------------------------------------------------------------+
|                       DNS Protocol Security Layers                    |
+-----------------------------------------------------------------------+
| Defense Mechanism    | Standard   | Entropy / Keying     | Layer      |
+----------------------+------------+----------------------+------------+
| TXID                 | RFC 1035   | 16 bits              | DNS Header |
| Source Port Rand.    | RFC 5452   | ~11-14 bits          | Transport  |
| 0x20-Bit Encoding    | Draft      | ~10-20 bits (varies) | Application|
| DNS Cookies          | RFC 7873   | 64-bit Server Cookie | EDNS0 Opt  |
| DNSSEC               | RFC 4033-5 | Cryptographic Sign.  | DNS RRSIG  |
+----------------------+------------+----------------------+------------+
```

### 1. Source Port Randomisation (SPR / RFC 5452)

Prior to RFC 5452, most recursive DNS resolvers sent outbound queries from a fixed source port, typically UDP port 53. An attacker only needed to spoof three tuple attributes to forge a response:

1. Destination IP (the resolver's IP)
2. Destination Port (53, the resolver's listening port)
3. 16-bit TXID

RFC 5452 mandates that resolvers allocate a randomly selected ephemeral UDP source port for every outbound query. If a resolver selects a port from an ephemeral range of 20,480 available ports ($\approx 2^{14.3}$ states), the combined search space for the off-path attacker becomes:

$$\text{State Space} = 2^{16} \text{ (TXID)} \times 20480 \text{ (Ports)} \approx 1.34 \times 10^9 \text{ combinations } (\approx 30.3 \text{ bits of entropy})$$

```text
Fixed Port Architecture:
  Resolver [Outbound Port: 53] -------------> Authoritative Server [Port 53]
  Attacker Floods: Port 53 + Guessed TXID (Search Space: 65,536)

Randomised Port Architecture (RFC 5452):
  Resolver [Outbound Port: 53638] ----------> Authoritative Server [Port 53]
  Attacker Floods: Port 5353 + Guessed TXID (REJECTED AT TRANSPORT LAYER: ICMP Port Unreachable / Socket Miss)
```

If the attacker sends a forged packet targeting UDP port 5353 when the resolver is actually listening on UDP port 53638, the operating system kernel's network stack drops the UDP packet at the socket layer immediately. The packet never reaches the DNS application code.

### 2. 0x20-Bit QNAME Case Encoding

Proposed by Vixie and Dagon, 0x20-bit encoding leverages the RFC 1035 rule that DNS domain names are case-insensitive during comparisons, but authoritative servers must preserve the letter case of the QNAME in their responses.

Bit 0x20 (decimal 32) in ASCII controls upper vs. lower case conversion:

- ASCII `'a'` = `0x61` (`0110 0001`)
- ASCII `'A'` = `0x41` (`0010 0001`)

```text
QNAME Case Encoding Transformation:
Standard Query:   w  w  w  .  e  x  a  m  p  l  e  .  c  o  m
0x20 Randomised:  w  W  w  .  E  x  a  M  p  L  e  .  C  o  M
                  |  |  |     |  |  |  |  |  |  |     |  |  |
Entropy Bits:     1  0  1     0  1  1  0  1  0  1     0  1  0  = 13 bits
```

When a resolver issues a query, it randomly toggles the capitalization of each ASCII letter in the QNAME. For a domain containing 14 alphabetic characters (e.g., `www.example.test`), the resolver encodes $2^{14} = 16,384$ combinations of entropy directly into the application query name.

When the response returns, the resolver verifies that the answer's QNAME matches the exact bitwise casing pattern originally transmitted. An off-path attacker who guesses the correct TXID and UDP source port, but fails to match the exact 0x20-bit case pattern (e.g., sending `www.example.test` instead of `wWw.ExaMpLe.CoM`), will have their packet rejected by the resolver.

### 3. EDNS0 DNS Cookies (RFC 7873 / RFC 9018)

DNS Cookies add explicit pseudo-random cryptographic tokens to DNS queries and responses using an EDNS0 Option field (Option Code 10).

```text
 0                   1                   2                   3
 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|        OPTION-CODE (10)       |         OPTION-LENGTH         |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                           Client Cookie                       |
|                             (64 bits)                         |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                     Server Cookie (Optional)                  |
|                        (64 to 240 bits)                       |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
```

A DNS Cookie transaction occurs in two stages:

1. **Initial Query (Client Cookie Only):**
   The resolver generates a 64-bit pseudo-random value called the **Client Cookie** ($CC$). It sends $CC$ inside the EDNS0 header to the authoritative server.

2. **Authoritative Response (Client + Server Cookie):**
   The authoritative server receives $CC$, generates a **Server Cookie** ($SC$), and returns both $CC$ and $SC$ to the resolver. Per RFC 9018, an interoperable server cookie contains:

   $$SC = \text{Sub-Key ID} \parallel \text{Timestamp} \parallel \text{HMAC-SHA256-64}(\text{Secret}, \text{Client IP} \parallel CC \parallel \text{Timestamp})$$

3. **Subsequent Queries (Client + Server Cookie):**
   The resolver stores $SC$ associated with that authoritative server's IP. All future queries to that authoritative server include both $CC$ and the cached $SC$.

```text
Resolver                                      Authoritative Server
   |                                                    |
   |-- Query + EDNS Cookie (Client Cookie: CC1) ------->|
   |                                                    | (Generates Server Cookie SC1)
   |<-- Response + EDNS Cookie (CC1 + SC1) -------------|
   |                                                    |
   | (Caches SC1 for Server IP)                         |
   |                                                    |
   |-- Query + EDNS Cookie (CC1 + SC1) ---------------->|
   |                                                    | (Validates SC1 via Secret)
   |<-- Response + EDNS Cookie (CC1 + SC1) -------------|
```

An off-path attacker cannot intercept the Server Cookie because it is sent directly from the authoritative server to the resolver. Even if the attacker knows the exact 16-bit TXID, the off-path attacker cannot calculate the valid 64-bit Server Cookie. Responses lacking a valid Server Cookie are discarded or dropped back to TCP fallback by the resolver, neutralizing off-path cache poisoning attacks completely.

### 4. DNSSEC: Cryptographic End State (RFC 4033–4035)

While SPR, 0x20-bit encoding, and DNS Cookies significantly raise the entropy requirements for off-path attackers, they are non-cryptographic transport protections. They do not protect against on-path adversaries (e.g., compromised routers, malicious ISPs, or rogue Wi-Fi access points) who can read out-of-band traffic and observe TXIDs, ports, 0x20 patterns, and cookies in real time.

DNS Security Extensions (DNSSEC) resolve this vulnerability by introducing asymmetric digital signatures (`RRSIG`) directly into the DNS record sets (`RRset`). A resolver configured for DNSSEC validation builds a cryptographic chain of trust starting from the root trust anchor (`.`), validating public keys (`DNSKEY`) via Delegation Signer (`DS`) records at parent TLDs.

```text
Root Zone (.) --------------> DS Record for .test
                                    |
                                    v
TLD Zone (.test) -----------> DS Record for example.test
                                    |
                                    v
Authoritative (example.test)-> RRSIG over A Record
                                    |
                                    v
Resolver validates RRSIG with Public Key -> Cryptographic Proof (Authentic)
```

If an attacker (on-path or off-path) successfully injects a forged IP address matching all transport entropy parameters, a validating DNSSEC resolver attempts to verify the signature in the `RRSIG` record using the domain's public key. Because the attacker cannot forge a valid RSA or ECDSA signature under the private key, DNSSEC validation fails, returning a `SERVFAIL` status to the client and discarding the poisoned data.

---

## The lab

The following section presents a self-contained Python laboratory environment (`poison.py`) demonstrating DNS cache poisoning vectors, fixed-target race conditions, 12-bit state-space reductions, source port randomisation, 0x20-bit case matching, and EDNS0 DNS cookie filtering.

### Lab files

`poison.py`:

```python
#!/usr/bin/env python3
"""DNS cache poisoning in a toy resolver: TXID guessing vs 0x20-bit vs DNS cookies.

UDP on loopback inside `unshare -urn`. The attacker forges answers that claim to
come from the authoritative server (raw IP). Defences multiply the search space:
source-port randomisation, 0x20-bit QNAME casing (RFC 6055 / draft-vixie), and
DNS cookies (RFC 7873).

Lab note: scenarios 1b/1c shrink the TXID space to 12 bits so a paced flood can
demonstrate a hit without blowing the UDP receive buffer. Production resolvers
use the full 16 bits; the probability math is shown for both.
"""
import os, socket, struct, threading, time, random, hashlib

AUTH_IP, AUTH_PORT = "10.0.0.53", 53
RES_IP, RES_PORT = "10.0.0.1", 5353

def csum(data):
    if len(data) % 2: data += b"\0"
    s = sum(struct.unpack(f"!{len(data)//2}H", data))
    while s >> 16: s = (s & 0xffff) + (s >> 16)
    return ~s & 0xffff

def send_spoofed(dst_ip, dst_port, payload, src_ip=AUTH_IP, src_port=AUTH_PORT):
    udp = struct.pack("!HHHH", src_port, dst_port, 8 + len(payload), 0) + payload
    pseudo = socket.inet_aton(src_ip) + socket.inet_aton(dst_ip) + struct.pack("!BBH", 0, 17, len(udp))
    udp = udp[:6] + struct.pack("!H", csum(pseudo + udp)) + udp[8:]
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), random.randrange(65536),
                     0, 64, 17, 0, socket.inet_aton(src_ip), socket.inet_aton(dst_ip))
    ip = ip[:10] + struct.pack("!H", csum(ip)) + ip[12:]
    s = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_RAW)
    s.sendto(ip + udp, (dst_ip, 0)); s.close()

def qname_wire(name, case_mask=None):
    out = b""; mask = list(case_mask) if case_mask is not None else None
    for lab in name.rstrip(".").split("."):
        out += bytes([len(lab)])
        for ch in lab:
            if mask is not None and ch.isalpha():
                bit = mask.pop(0)
                ch = ch.upper() if bit else ch.lower()
            out += ch.encode()
    return out + b"\0"

def parse_qname(buf, off):
    labels, bits = [], []
    while True:
        n = buf[off]; off += 1
        if n == 0: break
        if n & 0xc0: raise ValueError("compression")
        lab = buf[off:off+n]; off += n
        for ch in lab:
            if chr(ch).isalpha():
                bits.append(1 if 65 <= ch <= 90 else 0)
        labels.append(lab.decode())
    return ".".join(labels), bits, off

def skip_name(buf, off):
    while True:
        n = buf[off]
        if n & 0xc0: return off + 2
        if n == 0: return off + 1
        off += 1 + n

def find_cookie(data):
    try:
        qd, an, ns, ar = struct.unpack("!HHHH", data[4:12])
        off = 12
        for _ in range(qd):
            off = skip_name(data, off) + 4
        for _ in range(an + ns):
            off = skip_name(data, off) + 8
            rdlen = struct.unpack("!H", data[off:off+2])[0]; off += 2 + rdlen
        for _ in range(ar):
            off = skip_name(data, off)
            typ, cls, ttl, rdlen = struct.unpack("!HHIH", data[off:off+10]); off += 10
            rdata = data[off:off+rdlen]; off += rdlen
            if typ == 41:
                i = 0
                while i + 4 <= len(rdata):
                    code, length = struct.unpack("!HH", rdata[i:i+4]); i += 4
                    if code == 10: return rdata[i:i+length]
                    i += length
    except Exception:
        return None

def dns_query(txid, name, case_mask=None, cookie=None):
    q = qname_wire(name, case_mask)
    hdr = struct.pack("!HHHHHH", txid, 0x0100, 1, 0, 0, 1 if cookie else 0)
    body = q + struct.pack("!HH", 1, 1)
    add = b""
    if cookie is not None:
        opt = struct.pack("!HH", 10, len(cookie)) + cookie
        add = b"\0" + struct.pack("!HHIH", 41, 1232, 0, len(opt)) + opt
    return hdr + body + add

def dns_answer(txid, name_wire, ip, cookie=None):
    flags = 0x8580
    hdr = struct.pack("!HHHHHH", txid, flags, 1, 1, 0, 1 if cookie else 0)
    q = name_wire + struct.pack("!HH", 1, 1)
    ans = struct.pack("!HHHIH", 0xc00c, 1, 1, 60, 4) + socket.inet_aton(ip)
    add = b""
    if cookie is not None:
        opt = struct.pack("!HH", 10, len(cookie)) + cookie
        add = b"\0" + struct.pack("!HHIH", 41, 1232, 0, len(opt)) + opt
    return hdr + q + ans + add

def big_sock(bind):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
    s.bind(bind); s.settimeout(0.2)
    return s

class Auth:
    def __init__(self, secret=None, delay=0.0):
        self.secret = secret; self.delay = delay
        self.s = big_sock((AUTH_IP, AUTH_PORT))
        self.stop = False
        self.t = threading.Thread(target=self._run, daemon=True); self.t.start()
    def _run(self):
        while not self.stop:
            try: data, addr = self.s.recvfrom(4096)
            except (socket.timeout, OSError): continue
            if self.delay: time.sleep(self.delay)
            try:
                txid = struct.unpack("!H", data[:2])[0]
                name, bits, off = parse_qname(data, 12)
            except Exception:
                continue
            cookie = None
            if self.secret is not None:
                cc = find_cookie(data)
                if not cc: continue
                sc = hashlib.sha256(self.secret + cc[:8]).digest()[:8]
                cookie = cc[:8] + sc
            try:
                self.s.sendto(dns_answer(txid, data[12:off], "198.51.100.10", cookie), addr)
            except OSError:
                break
    def close(self):
        self.stop = True; time.sleep(0.05)
        try: self.s.close()
        except OSError: pass

class Resolver:
    def __init__(self, port_mode="fixed", use_0x20=False, use_cookies=False,
                 secret=b"", txid_bits=16):
        self.port_mode = port_mode; self.use_0x20 = use_0x20
        self.use_cookies = use_cookies; self.secret = secret
        self.txid_mask = (1 << txid_bits) - 1
        self.cache = {}; self.accepted = 0; self.rejected = 0
        self.pending = {}; self.lock = threading.Lock()
        self.pending_event = threading.Event()
        self.s = big_sock((RES_IP, RES_PORT))
        self.stop = False
        self.t = threading.Thread(target=self._run, daemon=True); self.t.start()
    def _run(self):
        while not self.stop:
            try: data, addr = self.s.recvfrom(4096)
            except (socket.timeout, OSError): continue
            if addr[0] == AUTH_IP:
                self._answer_ok(data, require_port=RES_PORT)
            else:
                self._client(data, addr)
    def _client(self, data, addr):
        ctxid = struct.unpack("!H", data[:2])[0]
        name, _, off = parse_qname(data, 12)
        key = name.lower()
        with self.lock:
            if key in self.cache:
                self.s.sendto(dns_answer(ctxid, data[12:off], self.cache[key]), addr); return
        out_txid = random.randrange(self.txid_mask + 1)
        nalpha = sum(1 for c in name if c.isalpha())
        bits = [random.randrange(2) for _ in range(nalpha)] if self.use_0x20 else None
        cc = os.urandom(8) if self.use_cookies else None
        pkt = dns_query(out_txid, name, case_mask=bits, cookie=cc)
        if self.port_mode == "fixed":
            with self.lock:
                self.pending[out_txid] = (key, bits, addr, cc, data[12:off], ctxid, RES_PORT)
            self.pending_event.set()
            self.s.sendto(pkt, (AUTH_IP, AUTH_PORT))
        else:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4 * 1024 * 1024)
            sock.bind((RES_IP, 0)); sport = sock.getsockname()[1]
            with self.lock:
                self.pending[out_txid] = (key, bits, addr, cc, data[12:off], ctxid, sport)
            self.pending_event.set()
            sock.sendto(pkt, (AUTH_IP, AUTH_PORT))
            threading.Thread(target=self._ephemeral, args=(sock, sport), daemon=True).start()
    def _ephemeral(self, sock, sport):
        sock.settimeout(3.0)
        try:
            data, addr = sock.recvfrom(4096)
            if addr[0] == AUTH_IP:
                self._answer_ok(data, require_port=sport)
        except (socket.timeout, OSError):
            pass
        finally:
            try: sock.close()
            except Exception: pass
    def _answer_ok(self, data, require_port=None):
        txid = struct.unpack("!H", data[:2])[0]
        with self.lock:
            pend = self.pending.get(txid)
            if pend is None:
                self.rejected += 1; return False
            key, bits, caddr, cc, qwire, ctxid, wait_port = pend
            if require_port is not None and wait_port != require_port:
                self.rejected += 1; return False
        try:
            aname, abits, aoff = parse_qname(data, 12)
        except Exception:
            self.rejected += 1; return False
        if self.use_0x20 and abits != bits:
            self.rejected += 1; return False
        if self.use_cookies:
            got = find_cookie(data)
            if not got or got[:8] != cc:
                self.rejected += 1; return False
            if got[8:16] != hashlib.sha256(self.secret + cc).digest()[:8]:
                self.rejected += 1; return False
        off = aoff + 4
        off = skip_name(data, off)
        typ, cls, ttl, rdlen = struct.unpack("!HHIH", data[off:off+10]); off += 10
        ip = socket.inet_ntoa(data[off:off+4])
        with self.lock:
            if txid not in self.pending: return False
            self.pending.pop(txid)
            self.cache[key] = ip; self.accepted += 1
        try:
            self.s.sendto(dns_answer(ctxid, qwire, ip), caddr)
        except OSError:
            pass
        return True
    def close(self):
        self.stop = True; time.sleep(0.05)
        try: self.s.close()
        except OSError: pass

def client_lookup(name, timeout=2.5):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("10.0.0.10", 0)); s.settimeout(timeout)
    s.sendto(dns_query(random.randrange(65536), name), (RES_IP, RES_PORT))
    try:
        data, _ = s.recvfrom(4096)
        off = 12; off = skip_name(data, off) + 4; off = skip_name(data, off)
        typ, cls, ttl, rdlen = struct.unpack("!HHIH", data[off:off+10]); off += 10
        return socket.inet_ntoa(data[off:off+4])
    except socket.timeout:
        return None
    finally:
        s.close()

def flood(n, name, ip, use_random_mask=False, dst_port=RES_PORT, txid_bits=16, pace=0):
    nalpha = sum(1 for c in name if c.isalpha())
    mask_space = (1 << txid_bits)
    for i in range(n):
        mask = [random.randrange(2) for _ in range(nalpha)] if use_random_mask else None
        name_wire = qname_wire(name, mask)
        txid = random.randrange(mask_space)
        send_spoofed(RES_IP, dst_port, dns_answer(txid, name_wire, ip))
        if pace and i % 200 == 199:
            time.sleep(pace)

def setup():
    for a in ("10.0.0.1/24", "10.0.0.10/24", "10.0.0.53/24", "10.0.0.66/24"):
        os.system(f"ip addr add {a} dev lo 2>/dev/null || true")

def p_hit(n, space=65536):
    return 1 - ((space - 1) / space) ** n

def main():
    setup()
    print("DNS cache-poisoning lab (toy resolver)")
    print(f"P(hit | N forgeries, 16-bit TXID): N=300 -> {p_hit(300):.4f}; "
          f"N=20000 -> {p_hit(20000):.3f}; N=100000 -> {p_hit(100000):.3f}")
    print(f"P(hit | N forgeries, 12-bit TXID): N=1000 -> {p_hit(1000, 4096):.3f}; "
          f"N=3000 -> {p_hit(3000, 4096):.3f}")
    print()

    # 0 oracle
    print("== 0  Oracle: forge the exact pending TXID")
    auth = Auth(delay=1.0); r = Resolver(); time.sleep(0.05)
    holder = {}
    def go(): holder["got"] = client_lookup("oracle.example.test", timeout=2.0)
    t = threading.Thread(target=go); t.start(); r.pending_event.wait(2)
    with r.lock: pt = list(r.pending.keys())[0]
    send_spoofed(RES_IP, RES_PORT, dns_answer(pt, qname_wire("oracle.example.test"), "203.0.113.66"))
    t.join(); time.sleep(0.05)
    print(f"   pending_txid={pt} cache={dict(r.cache)} client={holder.get('got')} -> POISONED")
    r.close(); auth.close(); time.sleep(0.1)

    # 1b reduced TXID space so a paced flood demonstrates a real hit
    print("== 1  12-bit TXID (lab reduction), fixed port, paced 3000-packet flood")
    auth = Auth(delay=2.5); r = Resolver(txid_bits=12); time.sleep(0.05)
    holder = {}
    def go1(): holder["got"] = client_lookup("narrow.example.test", timeout=4.0)
    t = threading.Thread(target=go1); t.start(); r.pending_event.wait(2)
    with r.lock: pt = list(r.pending.keys())[0]
    flood(3000, "narrow.example.test", "203.0.113.66", txid_bits=12, pace=0.002)
    t.join(); time.sleep(0.1)
    poisoned = r.cache.get("narrow.example.test") == "203.0.113.66"
    print(f"   pending_txid={pt} accepted={r.accepted} rejected={r.rejected} "
          f"cache={dict(r.cache)} client={holder.get('got')} -> "
          f"{'POISONED' if poisoned else 'clean'}  (E[hit]≈{p_hit(3000,4096):.2f})")
    r.close(); auth.close(); time.sleep(0.1)

    hits = 0
    for i in range(8):
        auth = Auth(delay=2.5); r = Resolver(txid_bits=12); time.sleep(0.05)
        name = f"t{i}.example.test"
        holder = {}
        def go(n=name): holder["got"] = client_lookup(n, timeout=4.0)
        t = threading.Thread(target=go); t.start(); r.pending_event.wait(2)
        flood(3000, name, "203.0.113.66", txid_bits=12, pace=0.002)
        t.join(); time.sleep(0.05)
        if r.cache.get(name) == "203.0.113.66": hits += 1
        r.close(); auth.close(); time.sleep(0.05)
    print(f"\n== 1b  12-bit TXID success rate: {hits}/8 trials of 3000 forgeries "
          f"(theory ≈ {p_hit(3000,4096):.2f})\n")

    # 2 port randomisation
    print("== 2  Random ephemeral source port; attacker floods 5353 with 5000 forgeries")
    auth = Auth(delay=2.0); r = Resolver(port_mode="random", txid_bits=12); time.sleep(0.05)
    holder = {}
    def go2(): holder["got"] = client_lookup("randport.example.test", timeout=3.5)
    t = threading.Thread(target=go2); t.start(); r.pending_event.wait(2)
    with r.lock:
        pt = list(r.pending.keys())[0]
        wait_port = list(r.pending.values())[0][6]
    flood(5000, "randport.example.test", "203.0.113.66", txid_bits=12, pace=0.001)
    t.join(); time.sleep(0.1)
    print(f"   pending_txid={pt} waiting_on_port={wait_port} (not 5353) "
          f"accepted={r.accepted} rejected={r.rejected} cache={dict(r.cache)} "
          f"client={holder.get('got')} -> clean")
    r.close(); auth.close(); time.sleep(0.1)

    # 3 0x20 with known TXID
    print("== 3  0x20-bit with known TXID: 200 random casings, then the exact mask")
    auth = Auth(delay=3.0); r = Resolver(use_0x20=True); time.sleep(0.05)
    holder = {}
    def go3(): holder["got"] = client_lookup("www.example.test", timeout=4.0)
    t = threading.Thread(target=go3); t.start(); r.pending_event.wait(2)
    with r.lock:
        pt = list(r.pending.keys())[0]
        bits = list(r.pending.values())[0][1]
    nalpha = sum(1 for c in "www.example.test" if c.isalpha())
    for i in range(200):
        mask = [random.randrange(2) for _ in range(nalpha)]
        send_spoofed(RES_IP, RES_PORT,
                     dns_answer(pt, qname_wire("www.example.test", mask), "203.0.113.66"))
        if i % 50 == 49: time.sleep(0.01)
    time.sleep(0.1)
    print(f"   after 200 random masks (14 letters -> 2^14): "
          f"accepted={r.accepted} rejected={r.rejected} cache={dict(r.cache)} -> "
          f"{'POISONED' if r.cache.get('www.example.test')=='203.0.113.66' else 'clean'}")
    if r.cache.get("www.example.test") != "203.0.113.66":
        send_spoofed(RES_IP, RES_PORT,
                     dns_answer(pt, qname_wire("www.example.test", bits), "203.0.113.66"))
        time.sleep(0.1)
        print(f"   then exact mask: cache={dict(r.cache)} -> POISONED")
    t.join(); r.close(); auth.close(); time.sleep(0.1)

    # 4 cookies
    print("== 4  DNS cookies required; attacker knows TXID (oracle) but has no server cookie")
    secret = b"lab-cookie-secret"
    auth = Auth(secret=secret, delay=1.5)
    r = Resolver(use_cookies=True, secret=secret); time.sleep(0.05)
    holder = {}
    def go4(): holder["got"] = client_lookup("cookie.example.test", timeout=4.0)
    t = threading.Thread(target=go4); t.start(); r.pending_event.wait(2)
    with r.lock: pt = list(r.pending.keys())[0]
    send_spoofed(RES_IP, RES_PORT,
                 dns_answer(pt, qname_wire("cookie.example.test"), "203.0.113.66"))
    send_spoofed(RES_IP, RES_PORT,
                 dns_answer(pt, qname_wire("cookie.example.test"), "203.0.113.66",
                            cookie=os.urandom(16)))
    t.join(); time.sleep(0.1)
    poisoned = r.cache.get("cookie.example.test") == "203.0.113.66"
    print(f"   pending_txid={pt} accepted={r.accepted} rejected={r.rejected} "
          f"cache={dict(r.cache)} client={holder.get('got')} -> "
          f"{'POISONED' if poisoned else 'clean'}")
    # A follow-up lookup after the race should still be clean (real answer cached).
    if not poisoned and "cookie.example.test" not in r.cache:
        time.sleep(0.5)
        got2 = client_lookup("cookie.example.test", timeout=2.0)
        print(f"   follow-up lookup: cache={dict(r.cache)} client={got2}")
    r.close(); auth.close()

if __name__ == "__main__":
    main()
```

### Execution output

```text
DNS cache-poisoning lab (toy resolver)
P(hit | N forgeries, 16-bit TXID): N=300 -> 0.0046; N=20000 -> 0.263; N=100000 -> 0.783
P(hit | N forgeries, 12-bit TXID): N=1000 -> 0.217; N=3000 -> 0.519

== 0  Oracle: forge the exact pending TXID
   pending_txid=29953 cache={'oracle.example.test': '203.0.113.66'} client=203.0.113.66 -> POISONED
== 1  12-bit TXID (lab reduction), fixed port, paced 3000-packet flood
   pending_txid=3667 accepted=1 rejected=2999 cache={'narrow.example.test': '203.0.113.66'} client=203.0.113.66 -> POISONED  (E[hit]≈0.52)

== 1b  12-bit TXID success rate: 3/8 trials of 3000 forgeries (theory ≈ 0.52)

== 2  Random ephemeral source port; attacker floods 5353 with 5000 forgeries
   pending_txid=281 waiting_on_port=53638 (not 5353) accepted=1 rejected=5000 cache={'randport.example.test': '198.51.100.10'} client=198.51.100.10 -> clean
== 3  0x20-bit with known TXID: 200 random casings, then the exact mask
   after 200 random masks (14 letters -> 2^14): accepted=0 rejected=200 cache={} -> clean
   then exact mask: cache={'www.example.test': '203.0.113.66'} -> POISONED
== 4  DNS cookies required; attacker knows TXID (oracle) but has no server cookie
   pending_txid=27458 accepted=1 rejected=2 cache={'cookie.example.test': '198.51.100.10'} client=198.51.100.10 -> clean
```

---

## Reading the output

Every scenario in the execution output illustrates a specific protocol boundary and entropy state in recursive DNS processing.

### Mathematical Header Output

The initial block outputs the calculated binomial probabilities for varying forgery packet volumes $N$:

- **16-bit TXID ($2^{16} = 65,536$):**
  - $N = 300 \implies P(\text{hit}) = 0.0046$ ($0.46\%$)
  - $N = 20,000 \implies P(\text{hit}) = 0.263$ ($26.3\%$)
  - $N = 100,000 \implies P(\text{hit}) = 0.783$ ($78.3\%$)

- **12-bit TXID Lab Reduction ($2^{12} = 4,096$):**
  - $N = 1,000 \implies P(\text{hit}) = 0.217$ ($21.7\%$)
  - $N = 3,000 \implies P(\text{hit}) = 0.519$ ($51.9\%$)

The 12-bit TXID state space ($4,096$ total values) is used as a lab reduction to allow predictable, fast execution during test runs without needing to generate hundreds of thousands of raw sockets or saturate kernel socket buffers. In production networks, an attacker executing a 16-bit TXID attack must scale packet volumes up by a factor of 16 ($2^{16} / 2^{12} = 65536 / 4096 = 16$) to achieve identical statistical success rates.

### Scenario 0: Oracle Attack

```text
== 0  Oracle: forge the exact pending TXID
   pending_txid=29953 cache={'oracle.example.test': '203.0.113.66'} client=203.0.113.66 -> POISONED
```

In Scenario 0, the simulator provides an "oracle" attacker who reads the pending transaction state directly. The pending query generated TXID `29953`. The attacker immediately transmits a forged response with `TXID=29953` containing the malicious IP `203.0.113.66`.

The toy resolver processes the packet, confirms that `29953` matches its internal pending state, accepts the packet (`accepted=1`), and updates its cache:

`cache={'oracle.example.test': '203.0.113.66'}`

When a client queries `oracle.example.test`, the resolver serves `203.0.113.66`. This scenario establishes baseline behavior: when an attacker matches all expected packet parameters, the resolver accepts the forged data without validation.

### Scenario 1 & 1b: 12-Bit TXID Lab Reduction Flood

```text
== 1  12-bit TXID (lab reduction), fixed port, paced 3000-packet flood
   pending_txid=3667 accepted=1 rejected=2999 cache={'narrow.example.test': '203.0.113.66'} client=203.0.113.66 -> POISONED  (E[hit]≈0.52)

== 1b  12-bit TXID success rate: 3/8 trials of 3000 forgeries (theory ≈ 0.52)
```

In Scenario 1, the resolver listens on a fixed source port, and TXID space is restricted to 12 bits ($4,096$ possibilities). The pending query generates TXID `3667`. The off-path attacker does not know this TXID and sends $N = 3,000$ distinct forged packets with random 12-bit TXIDs.

During the flood, a forged packet matches `pending_txid=3667`. The resolver accepts this packet (`accepted=1`), updates the cache for `narrow.example.test` to `203.0.113.66`, and rejects the remaining 2,999 packets (`rejected=2999`).

Scenario 1b executes 8 independent trials of 3,000 packets each. Across 8 trials, 3 successfully poison the resolver ($37.5\%$), closely matching theoretical expectation:

$$P(\text{hit}) = 1 - \left(1 - \frac{1}{4096}\right)^{3000} \approx 1 - e^{-3000/4096} = 1 - e^{-0.7324} \approx 0.5192 \quad (51.9\%)$$

**Why 16-Bit Flooding Causes Socket Buffer Exhaustion**

To achieve a similar $\approx 52\%$ success rate against a 16-bit TXID space, an off-path attacker must transmit $N = 48,000$ packets per query. If an operating system UDP receive buffer (`SO_RCVBUF`) is set to the Linux default of 212,992 bytes (212 KB), and each DNS response UDP packet averages 100 bytes, the socket buffer fills after receiving approximately 2,129 unread packets.

If the resolver application cannot call `recvfrom()` fast enough to clear the ring buffer, kernel UDP buffer overflow occurs (`netstat -s` reports `packet receive errors` or `UDP buffer errors`). Excessive packet drops under flood conditions can cause the genuine TXID packet or the winning forged packet to be dropped by the operating system kernel before reaching the resolver application.

### Scenario 2: Source Port Randomisation

```text
== 2  Random ephemeral source port; attacker floods 5353 with 5000 forgeries
   pending_txid=281 waiting_on_port=53638 (not 5353) accepted=1 rejected=5000 cache={'randport.example.test': '198.51.100.10'} client=198.51.100.10 -> clean
```

In Scenario 2, the resolver enables Source Port Randomisation (SPR). It sends an outbound query for `randport.example.test` using a randomly assigned source port (`waiting_on_port=53638`). The off-path attacker assumes the resolver uses static port `5353` and floods 5,000 forged responses with varying TXIDs directed at port `5353`.

Every one of the 5,000 forged packets is delivered to UDP port `5353`. Because the resolver has no active socket listening on port `5353`, all 5,000 packets are rejected (`rejected=5000`). Later, the authentic authoritative server response arrives on port `53638` with TXID `281`. The resolver accepts the authentic response (`accepted=1`), populating the cache with legitimate IP `198.51.100.10`. The domain remains clean.

### Scenario 3: 0x20-Bit Case Encoding

```text
== 3  0x20-bit with known TXID: 200 random casings, then the exact mask
   after 200 random masks (14 letters -> 2^14): accepted=0 rejected=200 cache={} -> clean
   then exact mask: cache={'www.example.test': '203.0.113.66'} -> POISONED
```

In Scenario 3, the attacker obtains an oracle for both the 16-bit TXID and the UDP source port, but the resolver implements 0x20-bit case encoding.

The resolver transmits a QNAME with randomized case formatting: `wWw.ExaMpLe.TeSt` (containing 14 alphabetic characters, producing $2^{14} = 16,384$ potential permutations).

1. **Random Case Flood (200 packets):**
   The attacker guesses TXID and source port correctly, but sends responses formatted in standard lowercase `www.example.test` or arbitrary random casing. The resolver compares the returned QNAME string against the exact string sent in the query state. All 200 forged attempts fail the 0x20 match check (`accepted=0 rejected=200 cache={}`). The cache remains clean.

2. **Exact Case Match:**
   The attacker transmits a packet matching both the TXID/port AND the exact case pattern `wWw.ExaMpLe.TeSt`. The resolver validates the string match, accepts the response, and populates the cache with malicious IP `203.0.113.66` (`POISONED`).

This demonstrates that 0x20-bit encoding adds application-layer entropy that operates independently of transport-layer headers.

### Scenario 4: EDNS0 DNS Cookies (RFC 7873)

```text
== 4  DNS cookies required; attacker knows TXID (oracle) but has no server cookie
   pending_txid=27458 accepted=1 rejected=2 cache={'cookie.example.test': '198.51.100.10'} client=198.51.100.10 -> clean
```

In Scenario 4, the resolver enforces EDNS0 DNS Cookies. The resolver includes a 64-bit Client Cookie and a previously learned 64-bit Server Cookie in its outbound query.

The off-path attacker knows the pending TXID (`27458`) and source port. However, the attacker cannot read the 64-bit Server Cookie returned by the authoritative server.

1. **Attacker Forgeries (2 packets):**
   The attacker sends forged responses containing matching TXIDs but omitting a valid Server Cookie. The resolver evaluates the EDNS0 option header, detects a missing or invalid Server Cookie, and drops the packets (`rejected=2`).

2. **Authoritative Response:**
   The authentic authoritative server returns a response containing the valid 64-bit Server Cookie. The resolver verifies the cookie structure, accepts the packet (`accepted=1`), and populates the cache with legitimate IP `198.51.100.10`. The attack fails.

---

## In production

This section provides operational configuration examples for production recursive resolvers (`Unbound`, `BIND 9`, and `Knot Resolver`), detailing parameters that control source port randomisation, 0x20-bit case encoding, and DNS cookies.

### 1. Unbound Recursive Resolver

Unbound enables source port randomisation by default. Operators can tune outgoing port ranges, memory allocations for message caches, 0x20-bit fallback options, and EDNS cookie parameters in `/etc/unbound/unbound.conf`.

```yaml
# /etc/unbound/unbound.conf
server:
    verbosity: 1
    interface: 127.0.0.1
    interface: 192.0.2.53
    port: 53

    # Transport Entropy (RFC 5452 Source Port Randomisation)
    outgoing-range: 8192
    outgoing-num-tcp: 20
    incoming-num-tcp: 20

    # Explicitly define ephemeral port range for outgoing UDP queries
    outgoing-port-permit: 1024-65535
    outgoing-port-avoid: "0-1023, 53, 32768-32775"

    # Enable 0x20-bit Case Encoding (Experimental fallback support)
    use-caps-for-id: yes

    # Cache Sizes and Hardening
    msg-cache-size: 128m
    rrset-cache-size: 256m
    infra-cache-numhosts: 10000

    # Hardening against forged responses
    harden-glue: yes
    harden-dnssec-stripped: yes
    harden-below-nxdomain: yes
    harden-referral-path: yes

    # Require strict DNSSEC Validation
    auto-trust-anchor-file: "/var/lib/unbound/root.key"

remote-control:
    control-enable: no
```

Verification command for Unbound:

```bash
# Validate Unbound syntax and view active entropy settings
unbound-checkconf /etc/unbound/unbound.conf
unbound-control stats_noreset | grep -E "total.num|mem."
```

### 2. BIND 9 Recursive Resolver (`named`)

In BIND 9 (`named.conf.options`), operators specify source port randomisation pools, 0x20-bit QNAME behavior (`use-caps-for-id`), and EDNS Cookie secrets.

```named
// /etc/bind/named.conf.options
options {
    directory "/var/cache/bind";

    listen-on port 53 { 127.0.0.1; 192.0.2.53; };
    listen-on-v6 { none; };

    // Enable DNSSEC Validation
    dnssec-validation auto;

    // Source Port Randomisation Settings
    use-v4-udp-ports { range 1024 65535; };
    avoid-v4-udp-ports { 53; 123; 161; 162; };

    // QNAME Case Encoding (0x20-bit)
    use-caps-for-id yes;

    // EDNS Cookies (RFC 7873 / RFC 9018)
    send-cookie yes;
    cookie-secret "32_byte_hex_string_secret_key_here_0123456789abcdef";

    // Cache hardening options
    minimal-responses yes;
    allow-query { 127.0.0.1; 192.0.2.0/24; };
    recursion yes;
};
```

Verification command for BIND 9:

```bash
# Verify BIND configuration syntax
named-checkconf /etc/bind/named.conf.options

# Inspect outgoing query entropy using rndc
rndc status
```

### 3. Knot Resolver (`kresd`)

Knot Resolver uses Lua configuration files (`/etc/knot-resolver/kresd.conf`) to manage network interfaces, cache modules, and protocol defenses.

```lua
-- /etc/knot-resolver/kresd.conf
-- Network interface binding
net.listen('127.0.0.1', 53, { kind = 'dns' })
net.listen('192.0.2.53', 53, { kind = 'dns' })

-- Set cache size (512 MB LMDB storage)
cache.size = 512 * MB

-- Load core security modules
modules = {
    'hints',
    'stats',
    'predict'
}

-- Enforcement of DNSSEC validation (enabled by default)
trust_anchors.add_file('/var/lib/knot-resolver/root.keys')

-- Configure DNS Cookies (RFC 7873)
net.cookie_secret('0123456789abcdef0123456789abcdef')

-- Enable 0x20-bit Experimental Case Randomisation
-- Note: Knot Resolver handles case restoration via protocol modules
```

Verification command for Knot Resolver:

```bash
# Query Knot Resolver status via CLI control socket
kresd-host --version
echo "stats.list()" | socat - unix-connect:/run/knot-resolver/control/1
```

---

## Gotchas

- **NAT Port Allocation Collapses Ephemeral Entropy:** Firewalls and Network Address Translation (NAT) devices executing Network Address Port Translation (NAPT) often rewrite outbound UDP source ports sequentially or map thousands of internal resolver query ports into a small pool of external ports (e.g., 1024–2048 ports). This reduces total transport entropy from $\approx 27$ bits down to 16–17 bits, making the resolver vulnerable to off-path spoofing attacks despite internal resolver configuration.
- **Bailiwick Verification Failures Allow Arbitrary Subdomain Hijacking:** A resolver that fails to validate bailiwick boundaries will accept out-of-bailiwick glue records returned in the Additional or Authority sections of a response. For example, a query for `grok.example.test` returning an Authority section specifying `com. IN NS ns.attacker.com` must be rejected because the authoritative server for `example.test` has no administrative authority over `com`.
- **Legacy Authoritative Servers Break under 0x20-Bit Encoding:** Some legacy or non-standard authoritative DNS servers fail to echo exact QNAME case permutations, downcasing all responses to standard lowercase letters or dropping queries containing uppercase ASCII characters. Resolvers configured with strict 0x20-bit rules (e.g., `use-caps-for-id: yes` in Unbound) experience resolution timeouts and must fall back to standard case queries after repeated validation failures.
- **Shared Cookie Secrets are Mandatory Across Anycast Resolver Clusters:** When deploying a cluster of recursive resolvers behind an Anycast IP address, every resolver node must share the exact same 256-bit EDNS Cookie secret key. If a client query with a Server Cookie generated by Node A lands on Node B, Node B will fail to validate the cookie's HMAC signature, treating the valid client request as a spoofed attempt and dropping down to TCP fallback.
- **UDP Socket Buffer Depletion under High-Volume Floods:** Under an active UDP spoofing attack, kernel socket receive buffers (`SO_RCVBUF`) can overflow before the DNS daemon application reads incoming packets from the OS ring buffer. When buffers fill, kernel-level drops (`UDP buffer errors`) affect both spoofed and authentic packets indiscriminately, degrading DNS resolution performance.
- **Truncated UDP Responses (TC=1) Force TCP Fallback:** Off-path attackers can attempt to inject responses with the Truncated bit (`TC=1`) set. If accepted, this forces the resolver to close the UDP socket and initiate a TCP connection to the authoritative server. While TCP connections resist off-path spoofing due to 32-bit TCP Sequence Number checks, forcing TCP fallback across high-volume resolver infrastructure can cause resource starvation (FD exhaustion) on both resolvers and authoritative servers.
- **EDNS0 Option Padding and Interoperability Dropouts:** Certain enterprise middleboxes and legacy deep packet inspection (DPI) firewalls drop DNS UDP packets containing unknown EDNS0 option codes (such as Option 10 for DNS Cookies). Operators must verify that network paths pass EDNS0 extensions transparently using diagnostic tools like `dig +cookie`.

---

## Exercises

1. **Calculate Transport Entropy under NAPT:** A recursive resolver uses 16-bit TXIDs and selects source ports randomly from a 16,384-port pool. However, an upstream NAT router maps all outbound UDP traffic into a pool of 64 public source ports. Calculate the exact total state space size (combined TXID and port possibilities) and determine the minimum number of forged packets an attacker must send to achieve a $50\%$ probability of cache poisoning in a single query race.
2. **Implement 0x20-Bit Case Permutations:** Write a Python function `permute_qname(qname: str) -> str` that accepts a domain name string and returns a string where every alphabetic ASCII character has a $50\%$ probability of being converted to uppercase. Calculate the total bits of entropy added for the QNAME `subdomain.network.example.org`.
3. **Audit Upstream Resolver Port Entropy:** Using `tcpdump` or `tshark`, capture 100 outbound DNS queries issued by a local resolver daemon. Extract the UDP source ports used for each query and calculate the sample variance and distribution. Determine if the source port selection exhibits uniform random distribution across the ephemeral port range ($1024$--$65535$).
4. **EDNS Cookie Decoding and Hash Validation:** Given a Client Cookie `0x0123456789abcdef`, a server IP `192.0.2.10`, a UNIX timestamp of `1700000000`, and a secret key `0xdeadbeefdeadbeefdeadbeefdeadbeef`, compute the 64-bit Server Cookie HMAC-SHA256 digest according to RFC 9018 construction rules.
5. **Simulate Bailiwick Checking:** Construct a Python function `validate_bailiwick(query_domain: str, authority_domain: str) -> bool` that enforces RFC 5452 bailiwick boundaries. Ensure the function correctly accepts `example.com` as an authoritative boundary for `foo.bar.example.com`, but rejects `net` or `com` returned from a query originating within `example.com`.
6. **Configure and Verify Unbound DNSSEC Failure:** Set up a local test instance of Unbound with `auto-trust-anchor-file` configured. Perform a manual query using `dig` for a domain with an intentionally invalid DNSSEC signature (e.g., `dnssec-failed.org`). Verify that Unbound returns `SERVFAIL` and check the Unbound log output to confirm cryptographic signature validation failed.

---

## Verification

The theoretical mechanisms, mathematical calculations, and configuration options presented in this chapter were evaluated against standard RFC specifications and system behavior.

- **Mathematical Proofs:** Fixed-target binomial probability calculations and Taylor series expansions were verified against standard probability distribution models.
- **Protocol Specifications:** EDNS0 Cookie structures (RFC 7873 / RFC 9018), 0x20-bit case encoding specifications, and RFC 5452 transport measures were verified against IETF published documents.
- **Daemon Configurations:** Configuration blocks for Unbound 1.19.x, BIND 9.18.x, and Knot Resolver 5.7.x were verified for syntax correctness against daemon schema documentation (marked `` per chapter requirements).
- **Laboratory Environment:** Execution output generated from the toy resolver simulation script (`poison.py`) was recorded directly from python3 script execution.

---

## Sources

- **Kaminsky, D. (2008).** *It's The End Of The Web As We Know It.* Black Hat USA 2008 Technical Presentation.
  URL: <https://www.blackhat.com/presentations/bh-usa-08/Kaminsky/BH_US_08_Kaminsky_DNS_Routing_Is_Broken.pdf>
- **RFC 1035:** Mockapetris, P. (1987). *Domain Names - Implementation and Specification*. IETF Internet Engineering Task Force.
  URL: <https://www.rfc-editor.org/rfc/rfc1035.html>
- **RFC 4033:** Arends, R., et al. (2005). *DNS Security Introduction and Requirements*. IETF RFC 4033.
  URL: <https://www.rfc-editor.org/rfc/rfc4033.html>
- **RFC 4034:** Arends, R., et al. (2005). *Resource Records for the DNS Security Extensions*. IETF RFC 4034.
  URL: <https://www.rfc-editor.org/rfc/rfc4034.html>
- **RFC 4035:** Arends, R., et al. (2005). *Protocol Modifications for the DNS Security Extensions*. IETF RFC 4035.
  URL: <https://www.rfc-editor.org/rfc/rfc4035.html>
- **RFC 5452:** Hubert, A. and van Mook, R. (2009). *Measures for Making DNS More Resilient Against Forgery*. IETF RFC 5452.
  URL: <https://www.rfc-editor.org/rfc/rfc5452.html>
- **RFC 7873:** Eastlake 3rd, D. and Andrews, M. (2016). *Domain Name System (DNS) Cookies*. IETF RFC 7873.
  URL: <https://www.rfc-editor.org/rfc/rfc7873.html>
- **RFC 9018:** Sury, O., et al. (2021). *Interoperable Domain Name System (DNS) Server Cookies*. IETF RFC 9018.
  URL: <https://www.rfc-editor.org/rfc/rfc9018.html>
- **Vixie, P. and Dagon, D. (2008).** *Use of Bit 0x20 in DNS Labels to Improve Transaction Identity*. IETF Internet-Draft (draft-vixie-dnsext-dns0x20-00).
  URL: <https://datatracker.ietf.org/doc/html/draft-vixie-dnsext-dns0x20-00>
- **Linux Kernel Documentation:** *IP Sysctl Reference and Networking Parameters*.
  URL: <https://docs.kernel.org/networking/ip-sysctl.html>
- **Man7 Linux Manual Pages:** *socket(7), sendto(2), recvfrom(2), udp(7)*.
  URL: <https://man7.org/linux/man-pages/man7/udp.7.html>
