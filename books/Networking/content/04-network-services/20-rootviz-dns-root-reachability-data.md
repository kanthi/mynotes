# Measuring the DNS root: RootViz reachability data, now open

The 13 DNS root server letters (A to M) are anycast services: the same address is announced from many sites, and a query lands wherever routing takes it. That makes "is the root reachable?" a question with a different answer from every network — and until recently, the data to answer it globally was mostly held by the root operators themselves. RootViz, a dashboard from SIDN Labs, shows root reachability and latency as seen by RIPE Atlas probes worldwide. On 15 December 2026, SIDN Labs released the RootViz source code and its daily datasets, so anyone can now reproduce the numbers or run the same analysis on their own service. See [DNS Authoritative and Recursive](05-dns-authoritative-and-recursive.md) for how root referrals work and [Anycast Services](19-anycast-services-and-dns.md) for why DNS suits anycast.

## What was released

- **Source code.** The full RootViz backend is on GitHub under the MIT licence.
- **Daily datasets.** Aggregated results are published as one tar file per root server letter per day, organised by year and month (for example `2026/11/A-2026-11-18.tar`). Each file holds 48 half-hour windows for both IPv4 and IPv6 as gzip-compressed JSON, with a `SHA256SUMS` file per month for verifying downloads. Each UTC day's archive appears the following morning. The datasets are licensed CC BY 4.0 — usable and adaptable, including commercially, with attribution.
- **API.** An API exposes the aggregated results directly; research and operational users can request a key from SIDN Labs (no commercial usage).

Everything is provided free, best-effort, and without warranty or an SLA, and may change or be withdrawn — so build monitoring on it with a fallback, not as a sole source of truth.

## Why it matters

The root system is shared infrastructure, and its reachability from end-user networks matters well beyond its operators. Since RootViz launched, root server operators have confirmed real events that the dashboard picked up. Opening the code and data serves two audiences: researchers, who can study reachability, latency, and possible interception over time and reproduce the published numbers; and operators, who can check RootViz output against their own monitoring or point the same aggregation at their own anycast service.

## Reading the data without fooling yourself

- **RootViz aggregates; it does not measure.** All measurements come from RIPE Atlas probes. Credit RIPE NCC and the probe hosts, and follow the RIPE Atlas terms.
- **Probe geography is uneven.** Probes are concentrated in Europe and North America, so per-economy and per-continent numbers reflect probe placement as much as root health. A "bad" region may simply be a sparsely probed one.
- **Counts are not all computed over the same probe set.** Read the caveats in the project's `METRICS.md` before comparing numbers across letters, windows, or address families.

## A small exercise

Download one day's archive for two different root letters, verify it against the month's `SHA256SUMS`, and compare the IPv4 and IPv6 windows: where do reachability or latency diverge, and is the divergence in the same half-hour windows for both letters (suggesting a measurement-side cause) or only one (suggesting a letter-specific event)? That distinction — shared cause versus local cause — is the core skill in reading any global measurement dataset.

## Sources

- [RootViz source code and daily datasets now available](https://blog.apnic.net/2026/12/15/rootviz-source-code-and-daily-datasets-now-available/) — APNIC Blog guest post by SIDN Labs, 15 December 2026.
