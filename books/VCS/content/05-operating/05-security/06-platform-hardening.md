---
title: Platform-Level Hardening
---

# Platform-Level Hardening

A Git forge—whether GitHub Enterprise, GitLab Self-Managed, or Forgejo/Gitea—is Tier-0 infrastructure. It holds every service's source code, deployment manifests, and CI/CD triggers. Hardening individual repositories without hardening the identity plane, token policies, runner infrastructure, and host operating system leaves administrative bypasses open across the entire organization.

## Identity, Authentication, and Token Hygiene

Compromised credentials account for the majority of forge breaches. Lock down human and machine authentication at the organization boundary:

- **Enforce SSO (SAML 2.0 / OIDC) + SCIM**: Require federated login from your corporate identity provider so offboarded employees lose Git and web access immediately via SCIM deprovisioning rather than waiting for manual org cleanup.
- **Require phishing-resistant MFA**: Mandate FIDO2/WebAuthn hardware keys or passkeys for organization membership; disallow SMS and email OTPs, and treat TOTP as a fallback only where hardware tokens are unavailable.
- **Replace long-lived SSH keys with SSH Certificates**: Provision short-lived (8–24 hour) SSH user certificates signed by an internal SSH Certificate Authority (Vault, step-ca, Teleport) so lost laptops cannot authenticate after certificate expiry.
- **Eliminate classic Personal Access Tokens (PATs)**: Disable classic, unscoped tokens. Require **fine-grained PATs** scoped to specific repositories, minimal permissions, mandatory expiration (e.g., 30–90 days), and admin approval before activation. Prefer GitHub Apps / GitLab Project Access Tokens for automation.

## Organization-Wide Repository Rulesets and Token Defaults

Individual repository admins routinely misconfigure or disable branch protections during urgent incidents. Enforce baseline governance at the **organization level** using GitHub Repository Rulesets or GitLab Group Push Rules:

- **Default `GITHUB_TOKEN` / `CI_JOB_TOKEN` to `read-only`**: Set organization-wide default workflow permissions to read-only contents and packages. Workflows that need `packages: write`, `pull-requests: write`, or `id-token: write` must declare them explicitly per job.
- **Baseline ruleset for `main` and `release/*`**:
  - Block deletions and force-pushes.
  - Require pull requests with at least 1–2 approvals and `CODEOWNERS` review for sensitive paths (`.github/workflows/`, `infra/`, `auth/`).
  - Dismiss stale approvals when new commits are pushed.
  - Require [Signed Commits on the Server](01-signed-commits-on-server.md) and linear history (squash or rebase merge).
  - Restrict who can bypass rulesets to a tightly audited break-glass team, and alert on every bypass event.
- **Approve external fork workflows**: Require maintainer approval before running CI workflows on pull requests from first-time contributors or external forks.

## Hardening Self-Hosted Git Infrastructure

When operating self-hosted GitLab, Forgejo, Gitea, or bare Git-over-SSH servers, harden the OS, SSH daemon, and network perimeter.

### SSH Daemon Isolation (`/etc/ssh/sshd_config`)

Dedicate a single unprivileged service user (`git`) with a forced command so SSH keys can only invoke the forge's Git shell—never an interactive login shell or port forward:

```text
# /etc/ssh/sshd_config.d/90-git-hardening.conf
Match User git
    PasswordAuthentication no
    KbdInteractiveAuthentication no
    PermitTTY no
    AllowTcpForwarding no
    AllowAgentForwarding no
    X11Forwarding no
    PermitUserEnvironment no
    PermitTunnel no
```

Pair this with `AuthorizedKeysCommand` querying your forge database or SSH CA principals rather than appending mutable entries to `~/.ssh/authorized_keys`.

### Webhook SSRF Protection and Signature Verification

Webhooks let the forge send HTTP `POST` requests to user-configured URLs on push or PR events. Without outbound filtering, a malicious user with repo-admin rights can register a webhook pointing to `http://169.254.169.254/latest/meta-data/` or internal Kubernetes services, turning the forge into an SSRF proxy.

- **Block private/link-local egress**: Configure the forge's outbound webhook allowlist/denylist (e.g., GitLab's *Outbound requests* settings or a dedicated egress proxy like Smokescreen) to block RFC 1918 (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`), loopback (`127.0.0.0/8`), and cloud metadata (`169.254.0.0/16`) ranges after DNS resolution.
- **Verify webhook HMAC signatures**: Every webhook receiver must validate the `X-Hub-Signature-256` (HMAC-SHA256) or `X-Gitlab-Token` header in constant time before parsing the payload.

### CI/CD Runner Isolation and Egress Control

- **Ephemeral single-use runners**: Provision runners in disposable microVMs (Firecracker, Kata Containers) or ephemeral Kubernetes pods destroyed immediately after one job completes. Never share a persistent VM across different repositories or untrusted PRs.
- **Egress filtering**: Restrict runner outbound network traffic to required package registries, container registries, and OIDC endpoints. Log and alert on unexpected outbound DNS queries or IP connections during builds.

## Audit Logging and Anomaly Detection

Stream forge audit logs continuously to your SIEM (Splunk, Datadog, Elastic, OpenSearch) and alert in real time on high-signal events:

- Creation of new PATs, OAuth apps, SSH keys, or repository deploy keys (especially write-enabled deploy keys).
- Changes to organization rulesets, branch protections, or `CODEOWNERS` files.
- Break-glass ruleset bypasses or direct pushes to protected branches.
- Sudden spikes in repository cloning (`git-upload-pack`) by a single user or token, indicating potential source-code exfiltration.
- Modifications to CI workflow files (`.github/workflows/*`, `.gitlab-ci.yml`) by non-platform engineers.

## Failure Modes and Pitfalls

- **Over-permissive `repo` admin roles**: Granting every engineering lead `Admin` on repositories lets them disable branch protection, add write-capable deploy keys, or read repository secrets. Separate `Maintain` (triage, merge, manage issues) from `Admin` (security settings, webhooks, ruleset overrides).
- **Stale deploy keys and machine users**: Deploy keys created for legacy servers often lack expiration dates and remain valid years after the server is decommissioned. Audit and rotate deploy keys quarterly, or replace them with short-lived GitHub App installation tokens.
- **Shared runner cache poisoning**: Allowing unreviewed PR branches to write to the same build cache key as `main` lets an attacker poison cached artifacts consumed by release builds. Scope CI caches strictly by branch (`main` can read/write `main` caches; PRs can only read `main` caches and write PR-isolated caches).
- **Unrestricted `git-daemon` or anonymous read**: Leaving internal self-hosted repositories accessible without authentication on a corporate LAN exposes proprietary code and internal credentials to any compromised workstation on the network.
