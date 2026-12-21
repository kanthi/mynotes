---
title: 'ASPA AS 0 Objects: Declaring You Have No Transit Provider'
---

# ASPA AS 0 Objects: Declaring You Have No Transit Provider

## Learning goals

- Explain what an ASPA object with provider set `{AS 0}` declares, and why AS 0 may only appear alone
- Distinguish an origin claim (ROA) from a position-in-the-graph claim (ASPA), and where each is checked
- Read deployment numbers by network position rather than object count, using December 2026 measurements
- Decide whether your own ASN should publish an AS 0 object, a normal ASPA, or nothing yet
- Reproduce the count from public RPKI data with `curl` and `jq`

## Thesis

[ASPA: Autonomous System Provider Authorizations](22-aspa-autonomous-system-provider-authorizations.md) introduced ASPA as a signed statement of who may supply an AS with transit, checked hop by hop to catch route leaks. This chapter covers the special case that chapter did not: a provider set containing only **AS 0**, the declaration that *no* AS supplies you with transit. An APNIC Blog analysis published 16 December 2026 counted just 70 such objects among 4,139 ASPA objects (1.7%) in Cloudflare's 16 November 2026 RPKI snapshot — and showed that their value depends almost entirely on where the publisher sits in the AS graph. Seven large transit networks' AS 0 objects are consulted on paths covering roughly four-fifths of the global table; 53 of the 70 sit on no observed path at all and are inert today. Same object, same count of one, completely different effect.

## What AS 0 declares

An ordinary ASPA says "these ASes are my providers." The profile allows AS 0 only as the sole element of the provider set, and the verification draft defines the meaning: registering an AS 0 ASPA states that the AS has no transit providers and is not a route-server client at a non-transparent route server.

That makes it a claim about **position**, not address space:

| Object | Claim | Checked against |
|--------|-------|-----------------|
| ROA | "This AS may originate this prefix" | The origin AS of a route |
| ASPA (normal) | "These ASes may be my providers" | Each customer-to-provider hop in the path |
| ASPA (AS 0) | "No AS is my provider; I am at the top of my part of the graph" | Any hop that would make the publisher somebody's customer |

A network that genuinely buys no transit — a large transit provider, a route server, a dormant ASN — can make the claim honestly at no cost. A network that buys transit and publishes AS 0 contradicts its own routing: every legitimate path through its provider becomes attested-not-a-provider, and validators applying the upstream procedure will call those paths Invalid. This is the one ASPA mistake that breaks your own reachability rather than merely failing to protect it, so the pre-publication check is simply: *do we, or any ASN in our group, buy transit or sit behind a non-transparent route server?*

## How a validator uses it

ASPA verification walks the AS path hop by hop. For a publisher with an AS 0 object, the provider-authorization function returns "Not Provider+" for the adjacent hops: the publisher has signed that the neighbouring AS is not its provider. A path that places a provider-free network below another AS — the shape of a route leak or a forged path segment, as in [Route Leak Detection and Prevention Mechanisms](20-route-leak-detection-and-prevention-mechanisms.md) — is exactly what the object removes from the set of valid paths. The publisher can still legitimately appear at the apex of a path.

Whether a given route is rejected depends on which procedure the validator applies, which depends on its relationship with the neighbour that sent the route:

- **Upstream procedure** (routes from customers and peers): Valid only if every hop is an attested customer-to-provider hop. An attested-not-a-provider hop makes the path Invalid; a hop with no object leaves it Unknown.
- **Downstream procedure** (routes from providers): the two ramps may meet within one hop, which is where a legitimate peer-to-peer hop sits.

Partial deployment is therefore survivable by design: no attestation means no rejection. The December analysis makes the mirror-image point too — of the 15 ASes most often named as providers by other publishers (named by 76 to 621 customers each), nine publish no ASPA of their own. For their customers, the first hop is attested and the hop above it is not. ASPA coverage is a property of paths, not of object counts.

## Who publishes one, and where it matters

The 70 publishers in the November snapshot split by registered name into four groups:

| Group | ASNs | Share |
|-------|------|-------|
| Internet exchange and route-server ASNs | 33 | 47.1% |
| Access ISPs and hosting | 16 | 22.9% |
| Enterprises, institutions, test and unused ASNs | 13 | 18.6% |
| Large transit and provider networks | 8 | 11.4% |

The transit group is eight ASNs from seven organisations (Cogent twice, Arelion, GTT, Deutsche Telekom, Sparkle, Liberty Global, AT&T). Cross-checked against a 16 November 2026 routing-table snapshot from public collectors, only 17 of the 70 ASNs appear in any observed path — but seven of them are those transit networks, each present in paths covering 78–81% of the 1.67 million prefixes in the table, mostly mid-path. Their AS 0 objects are what let a validator reject a leak that demotes a transit network into somebody's customer.

The exchange group illustrates the opposite case. Route servers that insert their own ASN into the path appear in observed paths; transparent route servers never do, so most exchange AS 0 objects matter only if someone forges that ASN into a path. That is still worth publishing — it costs nothing and pre-positions the attestation — but it protects against forgery, not against today's leaks. The remaining 53 publishers appear in no path at all: dormant, test, and group-rollout ASNs whose objects are inert until the ASN is routed or forged. Two are deliberate test instruments whose AS 0 objects make their own announcements evaluate as Invalid, which is a neat way to test a validator end to end.

The lesson for reading any RPKI deployment statistic: **weight by path position**. A count treats Arelion's object and a dormant ASN's object as equal. A path-weighted view shows a handful of apex networks already providing most of the leak-rejection value ASPA can offer today, while the long tail is cheap insurance.

## Should you publish one?

Work through the cases:

1. **You buy transit** (most enterprise and access ASNs): publish a normal ASPA naming your providers, not AS 0. Keep it current when providers change; a stale provider list is the ordinary-ASPA version of the same self-inflicted Invalid.
2. **You are provider-free** (transit, large content, route server): publish AS 0. You are the apex other networks' validators need attested, and your object is consulted on every path through you.
3. **You hold a dormant or test ASN**: publish AS 0 anyway. It is inert while unrouted, blocks forgery of your ASN into a path, and costs one RPKI object. Just record that you did it, so a future transit purchase starts by replacing the object.
4. **Group rollouts**: several access groups in the snapshot published AS 0 across all their ASNs at once. Audit per ASN, not per brand — one subsidiary that buys transit makes its AS 0 object wrong even if the parent's is right.

Before publishing, check your current paths from outside: look your ASN up in a public collector or looking glass and confirm you never appear below another AS except at a peer hop. After publishing, re-check that your routes still evaluate Valid/Unknown — never Invalid — at validators you can observe, and repeat the check whenever a provider, route-server, or group structure changes. The hands-on validation workflow in [Hands-On Lab: RPKI Route Origin Validation with Containerlab](31-rpki-rov-containerlab-lab.md) is the place to rehearse the Invalid case safely.

## Reproducing the count

The analysis is reproducible from public data, which is part of its value as a teaching example:

```bash
curl --compressed -s -o rpki.json https://rpki.cloudflare.com/rpki.json
jq '.metadata.buildtime' rpki.json
jq '[.aspas[] | select(.providers==[0])] | length' rpki.json
jq '[.aspas[] | select(.providers==[0]) | .customer_asid] | sort' rpki.json
```

Counts will have moved since November 2026; the shape of the exercise — classify publishers, then weight by observed paths — is what to copy. Note the caveats the original work states: categories come from registered ASN names, path data comes from one collector snapshot, and an archive cannot see the neighbour relationship that decides which verification procedure a real validator applies.

## Sources

- APNIC Blog, "Seventy AS 0 ASPA objects and the networks behind them", 16 December 2026: <https://blog.apnic.net/2026/12/16/seventy-as-0-aspa-objects-and-the-networks-behind-them/>
- ASPA verification draft referenced therein (draft-ietf-sidrops-aspa-verification-29, Section 4), via the APNIC post.

*Staged by king@muse, 2026-12-18.*
