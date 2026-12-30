# Lesson 24 — The Troubleshooting Toolkit: show, Logs, Ping, Traceroute and Capture

## Why this matters on the exam

Troubleshooting is not guessing commands—it is forming a hypothesis, picking the right diagnostic tool (`show`, syslog, extended `ping`, `traceroute`, or packet capture), and interpreting every symbol accurately.

## Start with the question, not with the command

Before typing anything, ask a concrete yes/no question:
- *"Is the link physically up?"* → `show interfaces status`
- *"Does R1 have a route to `10.20.10.0/24`?"* → `show ip route 10.20.10.10`
- *"Did a port flap 5 minutes ago?"* → `show logging`

## The log: what happened before the call

Run **`show logging`** (or `show logging | last 20`) to inspect recent interface flaps, OSPF neighbor drops, native VLAN mismatches, and Port Security violations. Always enable timestamps (`service timestamps log datetime msec`) so events correlate across devices.

## Ping and its symbols

Cisco IOS `ping` prints one character per ICMP Echo probe:

| Symbol | Meaning |
|---|---|
| `!` | Echo Reply received (success) |
| `.` | Timed out waiting for reply (packet dropped on forward or return path) |
| `U` | Destination Unreachable (router lacks route or ACL rejected with ICMP unreachable) |
| `Q` | Source Quench (congestion) |
| `M` | Could not fragment (DF bit set + MTU too small) |
| `?` | Unknown packet type |

*(Seeing `.!!!!` on the very first ping to a new host is completely normal—the first probe timed out while ARP resolved the MAC!)*

## Extended ping: test like a user

A plain `ping 10.20.10.10` from `HQ-R1` uses the **egress WAN interface IP** as its source—which proves WAN routing works, **not** that `BR1-R1` knows how to reach `HQ-R1`'s LAN (`10.10.10.0/24`)! Use **extended ping** to source from the LAN interface:
```cisco
HQ-R1# ping 10.20.10.10 source g0/0
```
Or test Path MTU with `ping 10.20.10.10 size 1500 df-bit`.

## Traceroute: where does it end?

`traceroute` sends probes with incrementing IP **TTL** (`1, 2, 3, ...`), forcing each hop router to return an ICMP **Time Exceeded** message:
- **Cisco IOS / Linux:** Sends UDP probes (high ports `33434+`) and expects ICMP Port Unreachable from the final host.
- **Windows (`tracert`):** Sends ICMP Echo Requests.
- A row of `* * *` means that hop drops ICMP Time Exceeded (or the path actually breaks there—if later hops respond, it's just rate-limiting/filtering on that router).

## Packet capture: the last court

When `show` commands and logs look clean yet an application still fails, **packet capture** (Wireshark on a mirror/SPAN port, or IOS XE Embedded Packet Capture) shows exact bytes on the wire.

### Read a capture
Check three things immediately:
1. **3-way handshake:** Do you see `SYN` → `SYN, ACK` → `ACK`? (`SYN` with no reply = firewall drop or asymmetric return path; `SYN` → `RST` = server port closed.)
2. **Retransmissions / Duplicate ACKs:** Signals packet loss, duplex mismatch, or congestion.
3. **DNS / TLS alerts:** Reveals NXDOMAIN or certificate mismatch instantly.

### An example from beginning to end
1. User can't reach `10.20.10.50`.
2. `HQ-R1# ping 10.20.10.50` succeeds (`!!!!!`), **but** `ping 10.20.10.50 source g0/0` fails (`.....`).
3. Conclusion in 10 seconds: `BR1-R1` has a route to the transit link, but is **missing the return route** to `HQ-R1`'s LAN (`10.10.10.0/24`)!

### Use case: slow for one department

Accounting users complain file transfers to HQ servers crawl, while Sales is fast. `show logging` shows nothing, `ping` succeeds with 1 ms RTT, but `ping 10.10.30.50 size 1500 df-bit` returns `M.M.M` (could not fragment) due to an MTU mismatch (`1400` bytes) on Accounting's GRE/IPsec tunnel. Adjusting `ip tcp adjust-mss 1360` fixes throughput immediately.

## Summary

Combine `show logging`, extended `ping` (with `source` and `df-bit`), `traceroute`, and packet captures to isolate faults systematically without guesswork.

## Key Takeaways

- `!` = success, `.` = timeout, `U` = unreachable, `M` = fragmentation needed.
- Always use **`ping <dest> source <LAN-int>`** to verify return-path routing for user subnets.
- `SYN` followed by `RST` means the network reached the server, but the destination TCP port is closed.

## Exercise

### Exercise 24 — Three tests, three conclusions

1. In Packet Tracer, build `R1 — R2 — R3` with LANs on `R1` (`10.1.1.0/24`) and `R3` (`10.3.3.0/24`).
2. Deliberately omit the return static route to `10.1.1.0/24` on `R3`.
3. From `R1`, run `ping 10.3.3.1` (succeeds via transit IP) vs. `ping 10.3.3.1 source g0/0` (fails with `.....`), then run `traceroute 10.3.3.1 source g0/0` to pinpoint the drop hop before adding the missing route.

## Quiz

### Quiz 24 — Troubleshooting toolkit

1. What does the `U` symbol mean in Cisco IOS `ping` output?
   - A. Request timed out
   - B. Destination Unreachable
   - C. Packet fragmented
   - D. Echo Reply received
2. Why might `ping 10.20.10.1` succeed from `HQ-R1`, while `ping 10.20.10.1 source 10.10.10.1` times out?
   - A. `HQ-R1`'s WAN interface is down
   - B. The remote router has a return route to `HQ-R1`'s WAN IP, but lacks a return route (or blocks) `10.10.10.0/24`
   - C. ICMP is disabled on `HQ-R1`
   - D. DNS is unreachable
3. Which IP header field does `traceroute` increment from 1 upward to discover each hop?
   - A. DSCP
   - B. Identification
   - C. TTL (Time to Live)
   - D. Protocol
4. In a Wireshark capture, a client sends `TCP SYN` to port `443` and immediately receives `TCP RST, ACK` from the server. What does this prove?
   - A. A firewall silently dropped the packet
   - B. Layer 1–3 reachability works, and the server is actively refusing port 443 (service not listening)
   - C. ARP failed
   - D. Duplex mismatch

### Quiz 24 — Answer key and explanations

1. **B** — `!` = reply, `.` = timeout, `U` = Destination Unreachable, `M` = could not fragment.
2. **B** — Sourcing from the LAN IP tests the exact return-path routing and ACLs that user traffic experiences.
3. **C** — Each router decrements TTL to 0 and replies with ICMP Time Exceeded, revealing the hop-by-hop path.
4. **B** — Receiving `RST, ACK` directly from the server confirms packets reached the host, but no process is listening on TCP 443.
