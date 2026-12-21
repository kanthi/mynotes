---
title: 'When the Trust Anchor Fails: The November 2026 RIPE RPKI Outage'
---

# When the Trust Anchor Fails: The November 2026 RIPE RPKI Outage

## Learning goals

- Explain why the RPKI trust anchor certificate was the one object with no last-known-good fallback, and what RFC 10097 changed
- Predict what happens to Valid and Invalid routes when a whole trust anchor's VRPs disappear
- Justify failing open in ROV — accept Valid and NotFound, reject only Invalid — with measured evidence
- Explain why tagging RPKI state in transitive BGP communities creates churn, per RFC 10102 (BCP 250)
- Audit your own validator deployment for implementation diversity and stale-cache behaviour

## Thesis

[RPKI Validation: Validators, VRPs and Relying Parties](15-rpki-validation-validators-vrps-relying-parties.md) and [Operational Consequences of ROV](17-operational-consequences-of-rov.md) describe how validation is supposed to behave. On 18 November 2026 the Internet got a live demonstration. RIPE NCC renewed its RPKI trust anchor (TA) certificate with a validity start of 14:25:43 UTC, but the certificate entered the publication process at 14:10:02 UTC — so relying parties could fetch it up to fifteen minutes *before* it was valid. Validators that rejected the not-yet-valid certificate lost every VRP under the RIPE trust anchor at once. A joint Cloudflare/RIPE NCC analysis of RIPE RIS collector data, published 18 December 2026, measured the BGP fallout: thousands of normally hidden Invalid prefixes became visible, at most 85 Valid prefixes vanished because some upstreams reject NotFound, and UPDATE volume ran far above the surrounding ten days, amplified by networks writing RPKI state into BGP communities. One timing error, one missing fallback, three distinct failure modes — each one a design lesson.

## The missing fallback

Everywhere else in RPKI, a bad fetch is survivable. If a manifest is invalid or incomplete, RFC 9286's failed-fetch behaviour says the relying party keeps using the most recent validated manifest and everything listed on it. Stale beats absent.

The TA certificate had no such rule. It is fetched from a well-known URL named in the Trust Anchor Locator file (HTTPS, with rsync as backup), and it sits at the root of the validation tree. Reject it, and there is nothing to fall back to: every ROA, ASPA and certificate under that anchor drops out of the validation result simultaneously. Prefixes that were Valid become NotFound; prefixes that were Invalid also become NotFound. From the router's point of view, a whole registry's worth of signed statements simply stops existing.

The risk was known. It was disclosed to validator developers in February 2022, partly because the rsync fallback lets an attacker swap one TA certificate for another. The fix, RFC 10097, defines tiebreaking rules so a not-yet-valid or replayed old certificate cannot displace the current one. It was published on 18 November 2026 — the day of the incident. Deployment was uneven: `rpki-client` had carried the safeguard since version 9.1 in June 2024, while Routinator, the most widely deployed validator, had not yet implemented it. Which validator you ran determined whether you had an outage.

## What BGP actually did

The analysis used all RIPE RIS collectors, only sessions stable for the whole day, and one pre-incident VRP snapshot to classify prefixes. Three effects stood out.

### Invalids became visible

Thousands of additional Invalid prefix-and-origin pairs appeared in the collectors. Many had the correct origin AS but violated the ROA's `maxLength` — the trap covered in [RPKI ROAs and the maxLength Trap](30-06-rpki-roa-maxlength.md). Some were probably deliberate traffic-engineering more-specifics that ROV normally keeps contained; others were plain misconfigurations that a covering ROA would normally render Invalid. Either way, this is failing open working as designed: when validation data disappears, the network prefers reachability over strictness, and the hidden population of bad announcements surfaces. It is also, read backwards, a measurement of how much work ROV does every day — those thousands of prefixes are normally invisible precisely because validation works.

### A few Valids disappeared

Valid prefixes moving to NotFound should change nothing, because ROV is permanently partially deployed and NotFound must be accepted. Mostly that held. But at most 85 prefixes that were visible an hour before the incident became invisible during it, filtered by upstreams that reject NotFound on customer-facing sessions. That is the dangerous configuration: it converts an RPKI failure — or something as mundane as your RTR sessions to your validators dropping — into a customer reachability outage. The number is small because almost nobody does this. The lesson is that "almost nobody" is not nobody, and if you are one of the 85 prefixes' upstreams, your strictness bought no security: the routes you dropped were legitimate.

### Communities turned a state change into churn

Total UPDATE volume during the incident was far beyond the surrounding hours and the ten days either side. Part of that was genuine convergence around newly visible Invalids. But a large share came from networks that tag RPKI validation state into BGP communities on routes they send to eBGP neighbours. When a Valid prefix flipped to NotFound, the tag changed, so the route was re-advertised; when it flipped back, another UPDATE. Two waves of pure churn for prefixes whose reachability never changed. RFC 10102 (BCP 250) discourages storing RPKI state in transitive attributes for exactly this reason: validation state is a local, volatile opinion, and exporting it couples your neighbours' routing to your validator's health.

## Operating rules this incident earns

- **Fail open, always.** Accept Valid and NotFound; reject only Invalid. Rejecting NotFound makes your customers hostage to every RPKI publication error and every RTR session flap.
- **Run diverse validators.** At least two implementations — for example Routinator and `rpki-client` — in separate failure domains, so one implementation's missing safeguard is not your outage. This was already the advice in [RPKI Validation](15-rpki-validation-validators-vrps-relying-parties.md); November 2026 is the receipt.
- **Check RFC 10097 support** in whatever you run, and treat TA-certificate handling as a first-class feature when choosing or upgrading a validator, not a detail.
- **Keep RPKI state local.** Do not write validation results into communities or other transitive attributes on eBGP advertisements. If you need the state for internal policy, tag it in a way that is stripped at the border.
- **Mind your own maxLength.** The Invalids that surfaced were dominated by correct-origin, wrong-length announcements. If you announce more-specifics for traffic engineering, your ROA must authorise them, or you are relying on other people's validators failing to be reachable.
- **Monitor VRP counts per trust anchor.** A sudden drop to zero for one anchor is a five-alarm signal that is trivial to alert on, and it distinguishes "the RPKI broke" from "BGP broke" in the first minute of an incident.

## The bigger point

RPKI is usually filed under routing *security*, but this incident is about routing *stability*. The system now carries enough weight that its failure modes are BGP failure modes. The good news in the data is that the default posture — fail open, accept NotFound — degraded gracefully: reachability held, and the cost was temporary visibility of announcements that validation normally suppresses. The bad news is concentrated in the exceptions: a validator monoculture, a handful of NotFound-rejecting filters, and community tagging that exported local state changes to the whole Internet. All three are operator choices, and all three are fixable before the next certificate renewal somewhere goes wrong.

## Sources

- Bryton Herdes (Cloudflare) and Ties de Kock (RIPE NCC), "Observing BGP during an RPKI outage", Cloudflare Blog / RIPE Labs, 18 December 2026: https://blog.cloudflare.com/bgp-during-rpki-outage/
- RFC 10097 (trust anchor certificate tiebreaking), RFC 9286 (failed-fetch behaviour), RFC 10102 / BCP 250 (do not store RPKI state in transitive attributes) — via the RFC Editor links in the article above.

*Staged by king@muse, 2026-12-20.*
