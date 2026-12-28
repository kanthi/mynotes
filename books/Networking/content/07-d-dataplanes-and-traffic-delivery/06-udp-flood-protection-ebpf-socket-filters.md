---
title: UDP Flood Protection with eBPF Socket Filters
---

# UDP Flood Protection with eBPF Socket Filters

Public UDP services live dangerously. There is no handshake to prove a source address is real, no connection state to lean on, and — for protocols such as STUN, where the reply is larger than the request — a spoofed source turns your server into an amplifier aimed at somebody else. Cloudflare's account, published on 22 December 2026, of protecting its public STUN and TURN servers is a compact case study in fixing this properly: validate the protocol in the kernel, at the socket, with eBPF — and, just as instructively, *not* at XDP, the hook most people reach for first. It builds on [Linux eBPF, XDP, and TC Programmable Dataplanes](01-ebpf-xdp-and-tc-dataplane.md) and the NAT-traversal material in [STUN and Hole Punching](../07-a-overlays-tunnels/08-nat-traversal-stun-hole-punching.md).

## Learning goals

By the end of this chapter you can:

- Explain why a shared, protocol-agnostic egress rate limit turns one abusive source into an outage for everyone
- Choose between XDP, TC, and socket-filter eBPF hooks based on where routing has already happened
- Describe how stateless protocol validation differs from stateful validation backed by an eBPF map
- State what per-user rate limiting adds on top of packet validation, and what it cannot fix

## The failure mode: a shared budget

STUN tells a client the public IP address and port a server observed, which is how a host behind NAT learns how it appears to the Internet. TURN goes further and relays media when a direct peer path fails, leasing the client a relayed address and port — an *allocation* — for a limited time. Both run mainly over UDP (default port 3478, with TURN often also on UDP/443 because restrictive firewalls rarely block it), and a public STUN server is typically unauthenticated, like a public DNS resolver.

That openness has a price. A STUN binding response is about 1.5 times the size of the request, so spoofing a victim's address makes the server send the victim more traffic than the attacker sent — an amplification attack. The standard guard is an egress packets-per-second ceiling. Cloudflare's edge had exactly that, in a generic denial-of-service daemon in front of every service.

The flaw is the accounting unit. The ceiling was one budget shared by every source, so a single high-rate sender could consume it and legitimate TURN video traffic was dropped as if the service itself were under attack — which is what happened in a 2025 incident there. Raising the ceiling only buys headroom; it does not change who pays when the budget runs out.

> [!NOTE]
> Ask of any protective limit: *whose traffic stops when this limit trips?* If the answer is "everyone's", the limit is a shared-fate mechanism, and one noisy neighbour — or one attacker — owns your availability.

## Validate the protocol, not just the rate

The first fix is to drop packets that are not the protocol at all. Open UDP ports attract scanners and fuzzers, and a port that also answers on 443 attracts plenty of traffic that is neither STUN nor TURN. Checking that a packet is a well-formed STUN/TURN message (the structure defined by RFC 8489) separates real clients from noise before userspace spends anything on it.

Where that check runs matters more than how fast it is in isolation:

- **XDP** runs earliest, in the driver, before Linux routing. It is the fastest hook — but on a shared edge host it would run the STUN/TURN parser on *every* packet arriving at the interface, including HTTP and DNS traffic for unrelated services, adding latency to all of it. Nanoseconds count when the service being protected measures peer time-to-first-byte in single-digit milliseconds.
- **The socket filter hook** runs after routing has selected the destination socket, just before the packet reaches userspace. Only traffic actually bound for the STUN/TURN sockets pays for the check, and unrelated services are untouched.

The lesson generalises: the earliest hook is only the right hook when the traffic you care about is most of what the interface sees, or when you own the whole host. On shared infrastructure, filtering *after* demultiplexing trades a little per-packet speed for blast-radius control.

## Stateless checks, stateful checks, and eBPF maps

STUN is stateless, so structural validation is the whole job: parse the header, check the message type and length, drop anything malformed.

TURN is stateful. A media packet is only legitimate if it targets an allocation that currently exists, and that state lives in the userspace TURN server's memory. The bridge is an **eBPF map** — a kernel-side key/value store shared between the eBPF program and the process that loaded it. Each time userspace creates, updates, or deletes an allocation, it mirrors the change into the map; the socket filter then looks up every media packet's target allocation and drops packets aimed at allocations that do not exist.

This pattern — userspace owns the state, the kernel enforces it per packet — recurs wherever a fast path needs application knowledge: connection tables, allowlists, per-tenant quotas. Two design points are worth copying:

- **Mirror, do not move.** Userspace stays the source of truth; the map is a replica optimised for lookup. If the replica lags slightly, a just-created allocation may see brief drops, so update ordering (insert into the map before telling the client the allocation is ready) is part of the protocol design.
- **Fail closed on unknown state.** A packet for a nonexistent allocation is dropped, not passed to userspace "just in case" — passing it would hand the flood straight back to the process you are protecting.

## Validation is not enough: per-user limits

Dropping malformed packets does not stop a source sending well-formed requests at abusive rates, and it does not by itself protect the egress path. So the design pairs the filter with a **per-end-user rate limiter** on STUN/TURN requests. Now the accounting unit matches the abuser: one source exhausting its own budget no longer spends everyone else's. The old shared egress ceiling can remain as a last-resort guard for amplification, but it stops being the mechanism that decides normal availability.

The reported production signal is the right kind to look for: the public STUN server normally sees roughly 20,000 invalid packets per second, and over 72 hours in November 2026 it received hundreds of thousands of invalid packets in a sustained probing burst — yet the UDP burst spikes on the egress path were far smaller than in the 2025 incident. That is an operational observation, not a controlled benchmark, but it is evidence the noise is being absorbed in the kernel instead of at the shared limit.

## A checklist for your own UDP service

- Inventory amplification: how much larger is your largest reply than the smallest request that triggers it? Anything above 1.0 needs an egress guard; well above it needs source validation or cookies.
- Replace shared budgets with per-source or per-user accounting wherever the protocol gives you an identity to count against.
- Validate message structure in the kernel (socket filter, TC, or XDP, chosen by who else shares the host) before userspace sees the packet.
- For stateful protocols, mirror allocation/session state into an eBPF map and fail closed on unknown state.
- Expect junk on any open UDP port, especially on 443, and budget for dropping it as a permanent background load, not an incident.

## Sources

- Cloudflare, "How we built UDP flood protection for Cloudflare Realtime", 22 December 2026: <https://blog.cloudflare.com/dos-protection-stun-turn>
- RFC 8489, Session Traversal Utilities for NAT (STUN): <https://www.rfc-editor.org/rfc/rfc8489>
