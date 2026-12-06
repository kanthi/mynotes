---
title: Cloud vs Data Center
---

# Cloud vs Data Center

With Bitbucket Server reaching End of Life in February 2024, Atlassian's VCS offering split permanently into two distinct platforms: **Bitbucket Cloud** and **Bitbucket Data Center**. Although both integrate with Jira and render similar pull-request workflows, they are separate codebases with different APIs, CI/CD capabilities, storage models, and extension runtimes.

## Side-by-Side Platform Comparison

| Dimension | Bitbucket Cloud | Bitbucket Data Center |
| :--- | :--- | :--- |
| **Hosting Model** | Multi-tenant SaaS (Atlassian Cloud) | Self-hosted JVM cluster (on-prem / IaaS / K8s) |
| **Organizational Hierarchy** | Workspace → Project → Repository | Global → Project → Repository |
| **REST API** | v2.0 (`/2.0/repositories/...`) | v1.0 (`/rest/api/1.0/projects/...`) |
| **Native CI/CD** | Bitbucket Pipelines (`bitbucket-pipelines.yml`) | None native (requires Jenkins, Bamboo, or external CI) |
| **Extensibility** | Atlassian Forge (serverless) / Connect (webhooks) | Java OSGi plugins (Marketplace `.jar`/`.obr` apps) |
| **Identity & SSO** | Atlassian Guard (SAML/SCIM via Atlassian org) | Built-in SAML/OIDC, Crowd, LDAP/Active Directory |
| **Git Storage** | Managed Atlassian cloud storage | Shared NFS/EFS or Bitbucket Mesh (distributed Raft) |
| **Rate Limits** | Strict per-workspace/user SaaS quotas | Configurable per-node/reverse-proxy limits |

## Why API and CI Divergence Matters

Teams migrating between Data Center and Cloud—or maintaining hybrid environments—cannot reuse automation scripts or CI definitions verbatim:

1. **Incompatible REST APIs**: Bitbucket Cloud uses API `2.0` with workspace slugs and cursor-based pagination (`next` URLs). Bitbucket Data Center uses API `1.0` with project keys, `start`/`limit` integer pagination, and different JSON payload schemas.
2. **Bitbucket Pipelines vs. External CI**: Bitbucket Cloud includes **Bitbucket Pipelines** (container-based CI/CD defined in `bitbucket-pipelines.yml`, with self-hosted Docker/Linux/Mac runners available for private network access). Bitbucket Data Center has no built-in CI engine; it relies on external Jenkins, Bamboo, or GitHub/GitLab runners communicating over webhooks and build-status APIs.
3. **Plugin Ecosystem Breakage**: Data Center relies heavily on Java OSGi plugins (such as ScriptRunner, Control Freak, or third-party merge-check apps) running inside the JVM. Those plugins do not run on Bitbucket Cloud, where extensions must be rebuilt on Atlassian Forge or external webhook services.

### Comparing API 2.0 (Cloud) and API 1.0 (Data Center)

Listing open pull requests requires completely different endpoints, authentication headers, and pagination handling on the two platforms:

```bash
# Bitbucket Cloud (API 2.0) - cursor pagination, workspace/repo slug
curl -sS -H "Authorization: Bearer ${BB_CLOUD_TOKEN}" \
  "https://api.bitbucket.org/2.0/repositories/${WORKSPACE}/${REPO}/pullrequests?state=OPEN" \
  | jq '.values[] | {id, title, author: .author.display_name}'

# Bitbucket Data Center (API 1.0) - offset pagination, projectKey/repoSlug
curl -sS -H "Authorization: Bearer ${BB_DC_HTTP_TOKEN}" \
  "https://bitbucket.internal/rest/api/1.0/projects/${PROJECT_KEY}/repos/${REPO}/pull-requests?state=OPEN&limit=25" \
  | jq '.values[] | {id, title, author: .author.user.displayName}'
```

## Migration and Parity Failure Modes

- **Assuming Bitbucket Cloud Migration Assistant (BCMA) migrates everything**: BCMA transfers repositories, pull requests, and users, but it cannot automatically convert Data Center OSGi plugin rules (custom Groovy ScriptRunner pre-receive hooks) or Jenkinsfiles into Bitbucket Cloud Forge apps or `bitbucket-pipelines.yml`.
- **Rate-limit throttling on Cloud**: CI tools or compliance scanners ported from Data Center that poll repository APIs aggressively hit Bitbucket Cloud's `429 Too Many Requests` limits (`1,000`–`60,000` req/hr depending on endpoint class), stalling release pipelines unless refactored to event-driven webhooks.
- **Network egress assumptions**: Data Center instances inside corporate VPCs reach internal Nexus/Artifactory/SonarQube servers directly. Moving to Bitbucket Cloud requires either exposing those services securely or deploying self-hosted Bitbucket Pipelines Runners inside the private network.

> [!WARNING]
> Never write cross-platform automation against Bitbucket without abstracting the API version (`2.0` vs `1.0`), pagination model (`next` URL vs `isLastPage`/`nextPageStart`), and authentication scheme (Atlassian API tokens/OAuth vs Data Center HTTP Access Tokens).
