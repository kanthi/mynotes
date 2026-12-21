---
title: Intro
---

# Intro

**BGP Security** — Examine interdomain routing security from first principles: BGP architecture, origin hijacks, route leaks, IRRs, RPKI/ROAs/ROV, BGPsec, ASPA, documented incidents, and a runnable Containerlab RPKI/ROV lab.

## How to use this part

Read sequentially for a full routing-security track, or jump straight to `31-rpki-rov-containerlab-lab.md` for hands-on RPKI validation.

## Chapters in this part

| Chapter | File |
|---------|------|
| [Why Routing Security Is Harder Than It Looks](00-why-routing-security-is-harder-than-it-looks.md) | `00-why-routing-security-is-harder-than-it-looks.md` |
| [The Architecture of Global Connectivity](01-architecture-of-global-connectivity.md) | `01-architecture-of-global-connectivity.md` |
| [Interdomain Routing Fundamentals](02-interdomain-routing-fundamentals.md) | `02-interdomain-routing-fundamentals.md` |
| [BGP Protocol Architecture](03-bgp-protocol-architecture.md) | `03-bgp-protocol-architecture.md` |
| [BGP Path Attributes and Policy Expression](04-bgp-path-attributes-and-policy-expression.md) | `04-bgp-path-attributes-and-policy-expression.md` |
| [The BGP Decision Process and Route Selection](05-bgp-decision-process-and-route-selection.md) | `05-bgp-decision-process-and-route-selection.md` |
| [Convergence, Stability and Propagation Dynamics](06-convergence-stability-and-propagation-dynamics.md) | `06-convergence-stability-and-propagation-dynamics.md` |
| [Historical Design Decisions and Their Security Consequences](07-historical-design-decisions-and-security-consequences.md) | `07-historical-design-decisions-and-security-consequences.md` |
| [The Threat Landscape: Accidents and Intentional Attacks](08-threat-landscape-accidents-and-attacks.md) | `08-threat-landscape-accidents-and-attacks.md` |
| [Origin Hijacking Attacks: Mechanics, Impact and Detection](09-origin-hijacking-attacks-mechanics-impact-detection.md) | `09-origin-hijacking-attacks-mechanics-impact-detection.md` |
| [Route Leaks and Policy Abuse](10-route-leaks-and-policy-abuse.md) | `10-route-leaks-and-policy-abuse.md` |
| [Advanced and Emerging Routing Threats](11-advanced-and-emerging-routing-threats.md) | `11-advanced-and-emerging-routing-threats.md` |
| [The Routing Registries: IRRs and Their Limitations](12-routing-registries-irrs-and-limitations.md) | `12-routing-registries-irrs-and-limitations.md` |
| [The RPKI Architecture: Resource Certificates and Trust Anchors](13-rpki-architecture-resource-certificates-and-trust-anchors.md) | `13-rpki-architecture-resource-certificates-and-trust-anchors.md` |
| [Route Origin Authorizations: The Core Authorization Object](14-route-origin-authorizations-core-object.md) | `14-route-origin-authorizations-core-object.md` |
| [RPKI Validation: Validators, VRPs and Relying Parties](15-rpki-validation-validators-vrps-relying-parties.md) | `15-rpki-validation-validators-vrps-relying-parties.md` |
| [RPKI-to-Router (RTR) and Route Origin Validation (ROV)](16-rpki-to-router-rtr-and-route-origin-validation-rov.md) | `16-rpki-to-router-rtr-and-route-origin-validation-rov.md` |
| [Operational Consequences of ROV: Invalid, Valid, NotFound and Real-World Effects](17-operational-consequences-of-rov.md) | `17-operational-consequences-of-rov.md` |
| [The Scope and Limits of RPKI and ROV](18-scope-and-limits-of-rpki-and-rov.md) | `18-scope-and-limits-of-rpki-and-rov.md` |
| [Complementary Mechanisms: IRR Filtering, Prefix Filters and AS_PATH Filters](19-complementary-mechanisms-irr-prefix-aspath-filters.md) | `19-complementary-mechanisms-irr-prefix-aspath-filters.md` |
| [Route Leak Detection and Prevention Mechanisms](20-route-leak-detection-and-prevention-mechanisms.md) | `20-route-leak-detection-and-prevention-mechanisms.md` |
| [BGPsec: Architecture, Security Guarantees and Deployment Reality](21-bgpsec-architecture-guarantees-deployment-reality.md) | `21-bgpsec-architecture-guarantees-deployment-reality.md` |
| [ASPA: Autonomous System Provider Authorizations](22-aspa-autonomous-system-provider-authorizations.md) | `22-aspa-autonomous-system-provider-authorizations.md` |
| [Designing and Implementing Routing Security in Your Network](23-designing-and-implementing-routing-security.md) | `23-designing-and-implementing-routing-security.md` |
| [Configuration Examples and Vendor-Specific Considerations](24-configuration-examples-vendor-specific-considerations.md) | `24-configuration-examples-vendor-specific-considerations.md` |
| [Troubleshooting Routing Security Controls](25-troubleshooting-routing-security-controls.md) | `25-troubleshooting-routing-security-controls.md` |
| [Monitoring, Measurement and Testing](26-monitoring-measurement-and-testing.md) | `26-monitoring-measurement-and-testing.md` |
| [Case Studies: Documented Routing Incidents](27-case-studies-documented-routing-incidents.md) | `27-case-studies-documented-routing-incidents.md` |
| [Economics, Governance and the Human Dimension](28-economics-governance-human-dimension.md) | `28-economics-governance-human-dimension.md` |
| [The Current State and Future of Internet Routing Security](29-current-state-and-future-of-internet-routing-security.md) | `29-current-state-and-future-of-internet-routing-security.md` |
| [BGP no_export and Well-Known Communities](30-05-bgp-no-export-community.md) | `30-05-bgp-no-export-community.md` |
| [RPKI ROAs and the maxLength Trap](30-06-rpki-roa-maxlength.md) | `30-06-rpki-roa-maxlength.md` |
| [Hands-On Lab: RPKI Route Origin Validation with Containerlab](31-rpki-rov-containerlab-lab.md) | `31-rpki-rov-containerlab-lab.md` |
| [ASPA AS 0 Objects: Declaring You Have No Transit Provider](32-aspa-as0-provider-free-networks.md) | `32-aspa-as0-provider-free-networks.md` |
| [When the Trust Anchor Fails: The November 2026 RIPE RPKI Outage](33-rpki-trust-anchor-outage-fail-open.md) | `33-rpki-trust-anchor-outage-fail-open.md` |
