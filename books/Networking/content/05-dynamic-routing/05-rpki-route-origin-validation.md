---
title: RPKI — Route Origin Validation
---

# RPKI — Route Origin Validation

BGP-4 has no built-in cryptographic verification. Any Autonomous System can originate an `UPDATE` claiming to own another organization's IP prefix—either maliciously (a BGP hijack) or through a fat-fingered `network` statement (an accidental origin leak). Traditional Internet Routing Registry (IRR) RPSL records help build static prefix filters, but IRR databases vary widely in freshness and authentication rigor.

**Resource Public Key Infrastructure (RPKI)** solves origin authentication cryptographically. It binds IP address blocks and AS numbers to X.509 certificates issued down a hierarchy from the five Regional Internet Registries (RIRs: ARIN, RIPE NCC, APNIC, LACNIC, AFRINIC), enabling any network operator to validate whether a BGP announcement comes from an authorized origin ASN.

## RPKI Architecture: ROAs, Validators, and RTR

RPKI separates heavy cryptographic verification from router forwarding planes by splitting the system into three layers:

1. **Route Origin Authorizations (ROAs, RFC 6482):** Signed objects published by prefix holders in RIR repositories. Each ROA specifies three fields:
   - `Prefix` (e.g., `203.0.113.0/24`)
   - `MaxLength` (e.g., `/24`)
   - `Origin ASN` (e.g., `AS65001`)
2. **Relying Party (RP) Validator:** Software running on dedicated servers (`rpki-client`, `Routinator`, or `StayRTR` + `OctoRPKI`) that periodically fetches repositories via RRDP (HTTPS) or rsync, verifies every cryptographic signature chain back to the RIR Trust Anchors, and compiles a clean table of **Validated ROA Payloads (VRPs)**.
3. **RPKI-to-Router Protocol (RTR, RFC 8210):** Lightweight binary protocol (TCP port `323` or `8282`, optionally wrapped in SSH or TLS) that streams incremental VRP updates from the RP validator to BGP routers.

![RPKI ROV lab](../../images/diagram-rpki-rov-lab.svg)

> [!IMPORTANT]
> Set ROA `MaxLength` **as tight as possible**—ideally equal to the exact prefix length you actually announce in BGP. Publishing a `/16` ROA with `maxLength: 24` when you only announce the `/16` allows an attacker to forge your origin ASN and hijack a more-specific `/24` that passes ROV as `Valid`.

## The Three ROV Validation States

When a BGP router evaluates an incoming route's `(Prefix, Origin ASN)` pair against its local VRP table (RFC 6811), it assigns one of three states:

| ROV State | Condition | Production Action (2025–2026) |
| :--- | :--- | :--- |
| **`Valid`** | At least one VRP covers the prefix, `prefix_len <= maxLength`, and `Origin ASN` matches. | Accept (and optionally prefer over `NotFound` in local policy). |
| **`Invalid`** | One or more VRPs cover the prefix, **but** none match both the `Origin ASN` and `maxLength`. | **Drop unconditionally** (`deny` on inbound eBGP policy). |
| **`NotFound`** | No VRP in the table covers the prefix at all. | Accept (fallback to IRR/max-prefix filters; majority of legacy un-signed space). |

In 2025–2026 production networks, **dropping RPKI `Invalid` routes on all eBGP ingress sessions** is mandatory baseline hygiene across Tier-1 providers, IXP route servers, and enterprise edges.

## Production Lab & Configuration Examples

### Deploying a Relying Party Validator (`rpki-client` + `StayRTR`)

In production, run **at least two redundant RP validators** using independent software stacks (for example, one `rpki-client` + `StayRTR` node and one `Routinator` node) so a single validator bug or repository hiccup never empties all VRPs simultaneously.

```bash
# On Debian/Ubuntu: run rpki-client to generate JSON VRPs and serve via StayRTR
sudo apt-get update && sudo apt-get install -y rpki-client
sudo rpki-client -j -d /var/cache/rpki-client /var/lib/rpki-client

# Run StayRTR listening on TCP port 8282 (or 323)
stayrtr -bind :8282 -cache /var/lib/rpki-client/json -checktime=false
```

### FRRouting (`frr.conf`)

Enable the `rpki` module in `/etc/frr/daemons` (`bgpd_options=" -A 127.0.0.1 -M rpki"`), connect to both validators with distinct preference values, and drop `Invalid` routes inbound:

```text
rpki
 rpki polling_period 300
 rpki expire_interval 3600
 rpki cache 10.255.10.11 8282 preference 1
 rpki cache 10.255.10.12 8282 preference 2
!
route-map RM-EBGP-IN deny 10
 match rpki invalid
!
route-map RM-EBGP-IN permit 20
 match rpki valid
 set local-preference 110
!
route-map RM-EBGP-IN permit 30
 match rpki notfound
 set local-preference 100
```

Verify RTR session health and test prefix validation via `vtysh`:

```bash
sudo vtysh -c "show rpki cache-connection" \
           -c "show rpki prefix-table" \
           -c "show bgp ipv4 unicast 203.0.113.0/24"
```

### BIRD2 (`bird.conf`)

BIRD2 evaluates RPKI directly inside filters via `roa_check()`:

```text
roa4 table r4;

protocol rpki rpki_validator_1 {
  roa4 { table r4; };
  remote "10.255.10.11" port 8282;
  retry keep 90;
  refresh keep 300;
  expire keep 3600;
}

filter ebgp_in {
  if roa_check(r4, net, bgp_path.last) = ROA_INVALID then {
    print "Rejecting RPKI Invalid: ", net, " AS", bgp_path.last;
    reject;
  }
  accept;
}
```

## Beyond Origin Validation: ASPA

RPKI ROV stops **origin** hijacks, but an attacker can still prepend a victim's ASN to the end of a forged `AS_PATH` (a **forged-origin** or **route-leak** attack) so the origin ASN matches the ROA. **ASPA (Autonomous System Provider Authorization)** extends RPKI by letting each AS publish a signed list of its authorized upstream transit providers. Routers can then cryptographically detect valley-free violations and route leaks along the entire `AS_PATH`, complementing ROV as adoption matures.

## Common Failure Modes

- **Validator Outage Expiring Router Caches:** If all RTR validators become unreachable and `expire_interval` (default 3600–7200 s) elapses, the router purges its VRP table. All routes transition to `NotFound`—which safely **fails open** rather than dropping the internet, provided your `route-map` permits `NotFound`. Never write a policy that *only* permits `Valid`.
- **Self-Inflicted Outage from Stale ROAs:** Announcing a new `/24` or migrating a prefix to a new upstream ASN without updating your RIR ROA first causes every ROV-enforcing Tier-1 and IXP globally to drop your prefix as `Invalid`. Always publish the new ROA **at least 1–2 hours before** announcing the BGP change.
- **`bgpd` Missing `-M rpki` Module Flag:** In FRRouting, `rpki` commands silently fail or refuse to commit if `bgpd` is not started with `-M rpki` in `/etc/frr/daemons`.
