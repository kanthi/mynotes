# Stateful WAF Detection: The Attack Is in the Pattern

A classic web application firewall (WAF) answers a per-request question: does *this* request carry a recognisable attack signature — a SQL injection payload, a path traversal, an exploit string for a known vulnerability? That question is necessary, and signature rules remain the first line of defence. But a growing class of attack never produces a single damning request. One client asks for `/backup.zip`, then `/.env`, tries a few passwords on the login page, then calls an admin API. Every request is individually plausible; the campaign is only visible across many requests, over minutes, and often across rotating IP addresses and TLS fingerprints. Spotting it requires **stateful detection**: judging a window of traffic against what is normal for that site, rather than judging each request in isolation.

Cloudflare's Autonomous WAF, announced in closed beta on 22 December 2026, is a concrete example of the pattern, and its design is worth understanding even if you never buy it — the same shape (baseline, candidate generation, scoring, human-approved rule) is what you would build from your own logs. It complements the inline, signature-based view in [Hardening Checklists](04-hardening-checklists.md); it does not replace it.

## Why per-request rules miss campaigns

Three shapes recur, and each defeats a different per-request control:

- **Agentic vulnerability scanning.** Automated frameworks chain off-the-shelf scanners, mine a site's JavaScript for API routes, and rotate tools, IP addresses and TLS fingerprints as they go. Most requests return 404 and match no signature; no single address sends enough to trip a rate limit. The signal is the *sequence* — backup archives, plugin admin endpoints, an administrator API — and the way the tooling changes mid-campaign.
- **Stateful attacks on one endpoint.** A login endpoint can receive a flood of ordinary-looking attempts from one client whose claimed browser disagrees with its TLS fingerprint. Each attempt is a valid login request; what makes it an attack is repetition against the same endpoint by the same client. Bot scores may rate most of it likely-human, and a rate-limit rule keyed on the wrong dimension never fires.
- **Anomalous shifts.** A botnet you have been blocking by its data-centre networks moves to residential providers in your visitors' own country, keeping the same fake user agents and TLS fingerprint. Your static rule described yesterday's attacker. The signal is the *change relative to your baseline*, which no static rule expresses.

The common thread: the unit of analysis has to move from the request to the campaign, and the reference point from a global signature catalogue to your own site's normal traffic.

## A funnel, not a bigger signature list

The design Cloudflare describes runs roughly every ten minutes per enrolled zone and compares recent traffic with that zone's own baseline, in three stages of increasing cost and selectivity:

1. **Heuristics find candidates.** Cheap statistical checks look for outliers: a client or fingerprint suddenly accounting for a large share of requests, unusual error rates, bursts against a single endpoint, sequences typical of scanning tools.
2. **A lightweight ML model scores them.** This stage exists to discard traffic that is unusual but benign — a marketing campaign, a new deployment, holiday shopping — before anything expensive runs. Scoring a window takes under a millisecond.
3. **LLMs confirm and explain.** Only the highest-scoring candidates get model review from complementary angles, combined with the earlier score. Past a severity threshold, a further model writes a plain-language summary and drafts a recommended rule. The decision to deploy stays with a human.

Two safety details matter more than the model choices. First, the models see compact traffic summaries and metadata, not request bodies, and attacker-controlled fields such as user agents and paths are treated as untrusted data — a necessary guard, since the input to your detector is partly written by the attacker and prompt injection is a real failure mode for LLM-in-the-loop security tooling. Second, inference runs on the provider's own infrastructure rather than a third-party AI service, so traffic metadata does not leave for analysis. If you build this yourself, both properties are worth copying deliberately; neither comes free.

## The recommended rule is the product

Detection without a safe mitigation is just an alert. The interesting discipline is in how the suggested rule is built and validated:

- **Never key on client IP.** Attackers rotate through shared residential addresses, so an IP block punishes bystanders and misses the campaign. Build the rule from attributes that are harder to change all at once: TLS fingerprint (JA4), network (ASN), user agent, HTTP method and path.
- **Replay before recommending.** The candidate rule is run against the zone's previous seven days of traffic first. A good rule matches a large share of the attack and almost nothing from the week before; if no rule passes that test, recommend none. In the beta's first 65 hours, 13 of 30 alerts came with a recommended challenge rule and 17 deliberately did not — declining to suggest an unsafe rule is a feature, not a miss.
- **Alert-only until trust is earned.** The beta never blocks, challenges or modifies requests; it alerts (email, PagerDuty or webhook) with evidence and a suggested rule. The planned next step is opt-in temporary rules, either human-approved per rule or deployed automatically and retired when they stop matching — with the loop re-running so that when the attacker switches tools, the rule updates.

That ordering — detect, explain, propose, validate against history, let a human decide, and only later automate — is the transferable lesson. It is also how you should evaluate any vendor's "autonomous" security claim: ask what the system does when it cannot find a safe action, and what evidence accompanies an alert.

## Reading the early numbers honestly

Cloudflare reports that on a held-out internal benchmark about 96% of high- and critical-severity alerts were real attacks, while catching about half the attacks in the set, with no false alarms across 180+ windows of quiet traffic — tuned to avoid false alarms first, at the cost of recall. The live beta (17 zones, 65 hours, 30 alerts grouped into 15 detections on four zones) found scanner, probe and scraping campaigns that had passed per-request defences untouched, including roughly 125,000 requests for internal documents in 15 minutes from one network and fingerprint, none of which triggered a WAF attack score individually.

Treat those figures as a vendor's early, small-sample report, not a measured detection rate: one sustained campaign accounted for most alerts, and traffic alone cannot tell whether a person, a script or an AI agent directed a campaign. The honest claim is narrower and still useful — windowed, baseline-relative detection finds a class of campaign that per-request signatures structurally cannot, and a replay-validated rule makes the finding actionable without collateral damage.

## What to do with this in your own stack

You do not need a beta invite to use the ideas:

- **Log for campaigns, not just requests.** Make sure your edge or WAF logs retain, per request, the fields a campaign view needs — TLS fingerprint, ASN, user agent, method, path, status — for at least a week, so candidate rules can be replayed against history before they block anyone.
- **Baseline per site.** Alert on deviation from your own normal (share of traffic by fingerprint or network, error-rate shifts, endpoint bursts), not only on absolute thresholds copied from someone else's traffic.
- **Write the rule-replay step into your runbook.** Before deploying any emergency WAF rule, run it in log-only mode or replay it against recent logs and record what legitimate traffic it would have caught. See [Runbooks and Incident Notes](../06-security-operations/09-runbooks-and-incident-notes.md).
- **Keep signatures on.** Stateful detection complements managed rules; known exploits should still die inline on the first request, not after a ten-minute analysis window.

> [!WARNING]
> An LLM in a detection loop is reading attacker-controlled text. Feed it summaries and metadata, treat paths and user agents as untrusted data, and never let model output deploy a blocking rule without a deterministic validation step — such as the seven-day replay — and, until trust is earned, a human decision.

## Sources

- Cloudflare, "Introducing Autonomous WAF: the attack is in the pattern", 22 December 2026: <https://blog.cloudflare.com/autonomous-waf>
