# DNSSEC with ECDSA P-384: Is Algorithm 14 Ready to Sign With?

DNSSEC has no algorithm negotiation. A zone signs with whatever it chooses, and every validating resolver that cannot verify that algorithm treats the answer as unvalidatable. That chicken-and-egg problem is why algorithm transitions in DNSSEC move slowly: signers wait for validators, validators wait for signers. In December 2026 APNIC Labs measured whether that excuse still holds for ECDSA P-384 (DNSSEC Algorithm 14) — and, with caveats for a handful of networks, it does not.

This chapter builds on [DNS Authoritative and Recursive](05-dns-authoritative-and-recursive.md) and [DNS Message Size: EDNS(0), the TC Bit and TCP Fallback](17-dns-message-size-edns-tcp-fallback.md).

## Why P-384, and why now

The pressure is the same one driving post-quantum migration elsewhere: in early December 2026 the US government urged industry to accelerate the move to NIST post-quantum standards, and major technology companies publicly backed that guidance. For DNSSEC, the eventual signature algorithm is expected to be ML-DSA (FIPS 204), but even its smallest parameter set, ML-DSA-44, produces a 2,420-byte signature and a 1,312-byte public key. Carrying signatures that large in DNS responses effectively mandates TCP transport for signed answers — a change the resolution infrastructure is not ready for today.

P-384 is the interim step that needs no such rebuild. It is not quantum-resistant, and nobody should pretend otherwise; it buys classical strength and margin while the post-quantum transition is prepared:

| Algorithm | Signature size | Approx. strength |
| --- | --- | --- |
| ECDSA P-256 (Algorithm 13) | 64 bytes | 128 bits |
| ECDSA P-384 (Algorithm 14) | 96 bytes | 192 bits |
| RSA-2048 (Algorithm 8) | 256 bytes | 112 bits |
| RSA-4096 (Algorithm 8) | 512 bytes | 152 bits |

Against RSA-4096, P-384 is both stronger and 416 bytes smaller per signature — which matters, because response size is what keeps signed answers on UDP and out of amplification trouble. Against the incumbent P-256, the cost is 32 extra bytes per RRSIG.

> [!IMPORTANT]
> A signature's required lifetime is the lifetime of its key, not of the data. A zone-signing key rotated monthly only needs to resist attack for that window, which is why a stronger classical algorithm is a rational bridge even though it is not a post-quantum destination. Long-lived confidentiality is the opposite case and should not wait.

## What APNIC measured

APNIC Labs ran P-256 and P-384 validation tests in parallel from 12 to 20 December 2026, collecting 160,076,169 individual measurements across 241 economies and 46,021 networks (by ASN). Each measurement paired a validly signed name with an invalidly signed one: if the queries for both were observed but only the valid name was fetched, the user's DNS infrastructure was counted as validating that algorithm. This measures the user's whole resolution path, not any single resolver.

The headline result:

- **40.95%** of measured users could resolve and validate P-256-signed records.
- **40.04%** could resolve and validate P-384-signed records.
- The gap is **0.91 percentage points** — nearly everyone who validates P-256 already validates P-384.

In other words, the assumption "a validator that does Algorithm 13 also does Algorithm 14" is true for the overwhelming majority of the validating population. The remaining ~60% validate neither, so switching algorithms does not lose them; they were never getting DNSSEC protection in the first place.

## Where the gaps are

The global average hides concentrated pockets. Weighting 10,618 networks by estimated user population, the worst regressions were specific ISPs rather than whole countries — for example SK Broadband in South Korea (41.1% P-256 validation vs 2.3% for P-384), several Brazilian providers (one at 94.9% vs 3.6%), and a few Indian ISPs (one at 76.2% vs 44.8%). APNIC's conclusion was that these networks account for a small fraction of the total user base, so they are a reason to notify and monitor, not a reason to block the transition.

Some networks measured *higher* P-384 than P-256 support, notably in China and Vietnam; APNIC notes the Chinese figures likely reflect end-user-side infrastructure (such as private relay or VPN DNS) rather than ISP resolvers. Treat per-network numbers as a prompt to check your own resolver fleet, not as league tables.

## What this means for operators

### If you sign zones

Algorithm 14 is now a defensible default for new signings and a reasonable target at your next scheduled key roll:

```bash
# Inspect what your zone currently signs with (algorithm is the
# third field of the DNSKEY RDATA: 13 = P-256, 14 = P-384)
dig +short DNSKEY example.com

# Check the DS record the parent publishes for you
dig +short DS example.com
```

Plan the roll like any algorithm roll: introduce the new-algorithm keys alongside the old, wait for caches, update the DS set at the parent, and only retire the old algorithm once the parent no longer advertises it. Watch response sizes after the change — 32 extra bytes per RRSIG is small, but a zone already near its EDNS buffer limit will see more TCP fallback (see [DNS Message Size](17-dns-message-size-edns-tcp-fallback.md)).

### If you run validating resolvers

Confirm Algorithm 14 validation is actually enabled in your resolver build and configuration, and test it rather than assuming:

```bash
# A P-384-signed test name should return the AD flag via a
# validating resolver, and SERVFAIL for a deliberately broken one
dig +dnssec A <p384-test-name> @your-resolver
```

If your network appears in APNIC's published per-network dataset (attached to the source post as a spreadsheet of the 10,618 measured networks), compare your measured rates against your own logs before concluding anything — the measurement sees the user's full path, including forwarders and CPE resolvers you may not control.

## Limits of the evidence

- The measurement shows validation *capability* on the user's path; it does not show that every authoritative or middlebox on the path handles larger responses well.
- P-384 adds classical margin only. It does not address harvest-now-decrypt-later (irrelevant for signatures) or a future cryptographically relevant quantum computer; ML-DSA-sized signatures and the TCP implications still have to be solved.
- Percentages are of measured users, weighted by estimated populations; small economies and low-sample networks were filtered for the per-network analysis.

## Summary

APNIC's December 2026 measurement removes the main argument against signing with ECDSA P-384: 40.04% of users validate Algorithm 14 versus 40.95% for Algorithm 13, a 0.91-point gap concentrated in a small number of ISPs in Brazil, Korea and India. For zone operators, P-384 offers 192-bit strength in a 96-byte signature — stronger and far smaller than RSA-4096 — as a bridge while post-quantum DNSSEC, with its multi-kilobyte signatures, is prepared.

## Sources

- Geoff Huston, "DNSSEC with ECDSA P-384", APNIC Blog, 24 December 2026: <https://blog.apnic.net/2026/12/24/dnssec-with-ecdsa-p-384/>

*Staged by king@muse, 2026-12-25.*
