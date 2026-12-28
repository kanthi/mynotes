---
title: Global Rate Limiting at the Edge
---

# Global Rate Limiting at the Edge

A rate limit is only as global as its counter. If every point of presence (PoP) counts on its own, a client whose requests land in several PoPs gets the limit several times over — and an origin-protection limit quietly stops protecting the origin. Cloudflare's global rate limiting, announced on 21 December 2026 in early access for Advanced Rate Limiting customers, is a worked example of fixing that without putting a cross-region round trip in the request path. The design lessons generalise to any distributed counter: API quotas, login-attempt limits, and abuse controls all face the same tension between accuracy and latency.

## Learning goals

By the end of this chapter you can:

- Explain why per-PoP counters fail for characteristics such as API keys, session IDs, and paths, but usually work for IP addresses
- Describe the discovery trick that avoids replicating every counter everywhere
- Explain tiered, push-based delta replication and why enforcement stays local and asynchronous
- State the failure mode during spikes and why a local fallback keeps protection from getting weaker
- Decide when a global counter is worth its complexity and when a local one is enough

## The arithmetic of local counters

Anycast sends each request to a nearby PoP (see [CDN Architecture and Edge Traffic Delivery](03-cdn-architecture-and-edge-delivery.md)). A traditional edge rate-limit rule is evaluated in that PoP, against a counter that only that PoP increments.

Consider a rule allowing 10 requests per 10 seconds for one API key. If six matching requests arrive in one city and six in another, each local counter reads six — below the threshold — while the origin receives twelve. Scale that across hundreds of PoPs and the effective limit is the configured limit multiplied by however many PoPs the traffic happens to spread across. The operator is left guessing a per-PoP number that might add up to the origin's real capacity, which is trial and error rather than engineering.

IP-based rules mostly escape this because an IP address's routing is geographically stable over the short, minute-scale windows rate limiting uses: the same source tends to reach the same PoP, so the local counter is nearly the global counter. The problem appears when the counting key is not tied to a place — an API key used from several regions, a session ID, a header value, or a cap on total requests to one expensive path regardless of source.

> [!NOTE]
> The question to ask about any distributed limit is: *what is the counting key, and how widely can one key's traffic spread?* If one key can plausibly appear in many locations at once, local counters undercount by design.

## Do not replicate everything: discover what is global

The naive fix — copy every counter to every PoP — collapses under cardinality. Cloudflare reports tens of billions of active counters, because rules can count on high-cardinality characteristics such as session IDs and API keys. Replicating all of them to more than 340 data centres would spend enormous bandwidth moving values that nobody elsewhere will ever read.

Measurement changed the shape of the problem. Sampling its own request analytics, Cloudflare found that about 99% of counters are incremented from a single data centre within observed 10-minute and 12-hour windows, and the fall-off is steep: keys seen in two data centres are over a hundred times rarer than keys seen in one. So the real task is not replication at scale; it is *finding the roughly 1% of counters that need replicating*, quickly and cheaply.

The discovery service does exactly that. Each data centre sends tiny hash fingerprints of its active counter keys to a central top tier, which records where each fingerprint came from. When the same fingerprint arrives from a second data centre, that counter is "promoted": the data-centre tier is told this key must now be replicated up the hierarchy. Two details make this practical:

- **Fingerprints, not keys.** Hashes are small, and a collision is harmless — it merely causes an extra counter to be replicated. Exactness is not required from the discovery layer, only from the counters themselves.
- **Observation, not prediction.** An earlier approach tried to predict which counters might become global; that produced edge cases and behaviour nobody could explain. Observing actual multi-site access is simpler to reason about and to debug.

This is a reusable pattern: when most state is local and a little is global, spend a cheap signal (a fingerprint, a Bloom-filter-style summary, a sampled report) to find the global minority instead of synchronising everything.

## Tiered push replication, local enforcement

Once a counter is promoted, its updates travel through a push-based hierarchy rather than a 340-way fan-out:

1. **Proxy tier.** The bottom tier runs in-process inside the request proxy, so counting adds minimal overhead to each request. It periodically syncs delta updates — increments, not absolute values — up to the next tier.
2. **Data-centre tier.** Aggregates values from its proxies, forwards key fingerprints for discovery, and receives promotions.
3. **Region tier.** Exchanges aggregated counter state peer-to-peer with other regions. Lower tiers subscribe to the counters they need and apply backpressure when they cannot keep up, so a small PoP is not flooded by a large one's traffic.

The whole system is in-memory, with a cache policy and per-counter expiration deciding what to keep. Enforcement, crucially, never leaves the PoP: each data centre evaluates incoming requests against the latest global total it has received. There is no synchronous cross-region check, so request latency does not grow — but the global total is necessarily a slightly stale view.

## The spike window and the local fallback

Asynchronous counting has an honest failure mode: during a sharp spike, extra requests can pass before every PoP learns the global threshold has been crossed. Two mitigations keep this bounded:

- **Local enforcement continues in parallel.** Each PoP also checks the rule against its own local count, exactly as before. If one PoP alone crosses the limit, it starts enforcing immediately, without waiting for the global view.
- **Fallback, not failure.** If global coordination is delayed or unavailable, rules degrade to per-PoP enforcement. Protection is never weaker than it was without global counting; it is only less precise.

That ordering — global accuracy when available, local safety always — is the right default for protective controls. A quota system that fails open when its coordinator is unreachable turns an outage into an abuse window.

There are also deliberate exclusions. Rules counting on `ip.src` or `cf.unique_visitor_id` do not use global counters, because those keys are already effectively local. In the dashboard the feature is a *Use global rate limiting* option on the rule; via the API it corresponds to dropping `cf.colo.id` from the rule's `characteristics`, which is a neat tell: the data-centre ID was part of the counting key all along, and global counting is what you get when you remove it and pay for the coordination.

## When is a global counter worth it?

Reach for global counting when all of these hold:

- The counting key can genuinely appear in several locations within one counting window (API keys, tenant IDs, paths, expensive operations).
- The limit protects a shared, finite resource — origin capacity, a downstream API quota, a costly computation — so overshoot has a real cost.
- Slight, bounded overshoot during spikes is acceptable. If the limit must be exact (billing-grade metering, a hard contractual cap), asynchronous replication is the wrong tool; you need synchronous coordination and must accept its latency and availability costs.

Stay local when the key is place-bound (source IP, a single tenant pinned to one region), when the limit is a coarse abuse brake rather than a capacity guarantee, or when the operational cost of a coordination layer outweighs the overshoot it prevents.

### A small simulation

You can feel the arithmetic with a few lines of Python: split one key's requests across PoPs and compare local and global enforcement.

```python
limit = 10            # requests per window
arrivals = {"SFO": 6, "LHR": 6, "SIN": 6}

local_allowed = sum(min(n, limit) for n in arrivals.values())
global_allowed = min(sum(arrivals.values()), limit)

print(f"origin sees with local counters:  {local_allowed}")
print(f"origin sees with a global counter: {global_allowed}")
```

With three PoPs the origin receives 18 requests under local counting against a configured limit of 10 — and the gap grows with every additional PoP the key touches.

## Notes and pitfalls

- **Early access is not general availability.** As announced, global rate limiting is in early access for Advanced Rate Limiting customers, enabled via the account team, with general availability (including for Workers) planned longer term. High-cardinality keys still stress the discovery service, and shrinking the propagation window is unfinished work. Treat exact behaviour as subject to change.
- **Global counting does not replace DDoS protection.** Volumetric, IP-based attack absorption is a separate, already-coordinated system; global rate limiting is for customer-defined, application-level limits.
- **Watch the key cardinality.** Every distinct characteristic value is a counter to fingerprint, track, and expire. Counting on session IDs or API keys is powerful precisely because it is expensive; choose characteristics deliberately.
- **Test the degraded mode.** If you build or buy a system like this, verify behaviour when coordination lags: enforcement should fall back to local limits, never to no limits.

## Sources

- Cloudflare, "Introducing global rate limiting", 21 December 2026: <https://blog.cloudflare.com/global-rate-limiting>

*Chapter added by king@muse from the source above; wording is original.*
