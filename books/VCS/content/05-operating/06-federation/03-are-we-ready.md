---
title: Are We Ready?
---

# Are We Ready?

Federated code hosting works today for specific workflows—cross-instance discovery, mailing-list patch review, and peer-to-peer mirroring—but full drop-in parity with centralized SaaS forges remains incomplete in several critical operational areas. Deploying federation in production requires understanding which problems are solved and which still demand centralized fallbacks.

## Unsolved and Partially Solved Operational Gaps

### 1. Identity Portability and Key Continuity

ActivityPub-based federation ties every user and repository to a DNS domain (`@alice@forge-a.example`). If `forge-a.example` shuts down or loses its domain registration, every federated identity, follower graph, and comment attribution anchored to that hostname breaks. Key-based systems such as Radicle (`did:key`) solve domain lock-in, but shift the burden to key rotation, revocation, and multi-device key synchronization—problems that most enterprise SSO/SAML/OIDC directories handle centrally today.

### 2. Distributed Authorization and Merge Authority

In a centralized forge, branch protection is enforced by a single server that checks: *Did Alice approve, did CI pass, and is Alice in the `maintainers` group?* Across federated or peer-to-peer nodes, two nodes can temporarily observe different sets of approvals or different states of `main`.

- **Radicle** addresses this with a signed `refs/rad/id` delegate document requiring a threshold quorum of maintainer signatures to advance canonical refs.
- **Forgejo / ForgeFed** keeps canonical merge authority on the *originating repository's home instance*, treating remote instances as contributors rather than co-owners of the target branch.

### 3. Cross-Instance CI/CD and Secret Isolation

Running CI on a federated pull request introduces an acute trust boundary:

- A remote contributor on `forge-b.example` opens a PR against `forge-a.example`.
- `forge-a.example` cannot blindly execute `.github/workflows/` or `.forgejo/workflows/` from an untrusted fork with access to deployment secrets, internal registries, or persistent runner caches.
- In 2025–2026, most federated setups either restrict automated CI to trusted local maintainers (requiring a maintainer to label/approve a run) or execute untrusted PR builds inside ephemeral, network-isolated microVMs (Firecracker/Kata) with zero secret injection.

### 4. Spam, Abuse, and Resource Quotas

Centralized forges deploy dedicated trust-and-safety teams, behavioral rate limiters, and billing gates to block crypto-mining CI abuse and automated issue spam. In an open federated network:

- Any newly spun-up malicious instance can flood public ActivityPub inboxes with thousands of fake issues or PRs.
- Public seed nodes must enforce strict repository size limits, connection rate limits, and allowlists/blocklists (`instance.blocklist`) to avoid storage exhaustion.

> [!WARNING]
> Never expose an open, unmoderated federated forge or public CI runner pool directly to the internet without per-instance rate limits, strict registration controls, and isolated ephemeral build sandboxes.

## 2025–2026 Production Readiness Matrix

| Use Case | Readiness | Recommended Architecture |
| :--- | :--- | :--- |
| **Multi-vendor redundancy & exit strategy** | **Production-ready** | Self-hosted Forgejo/GitLab + multi-remote Git mirrors + SSH-signed commits + scheduled F3/API backups |
| **Open-source patch collaboration** | **Production-ready** | `git send-email` + `b4` + `public-inbox` mirrors (`lore.kernel.org` pattern) |
| **Peer-to-peer / censorship-resistant OSS** | **Usable for early adopters** | Radicle with dedicated team seed nodes and SSH/Ed25519 key discipline |
| **Cross-instance enterprise PRs + shared CI** | **Not ready for general enterprise** | Keep a single authoritative self-hosted forge per org; use OIDC federation for auth and wait for ForgeFed v1+ maturity |

## A Practical Migration Path

Organizations that want independence from single-vendor SaaS today without betting on experimental federation protocols can achieve 90% of the resilience in three steps:

1. **Enforce cryptographic authorship**: Require `gpg.format = ssh` signatures on all release tags and protected branch merges so history is verifiable regardless of host.
2. **Automate multi-remote Git mirroring**: Mirror bare repositories continuously to at least two independent hosts or object-storage-backed `git bundle` archives.
3. **Export collaboration metadata regularly**: Run automated exports (F3 or forge API snapshots) into versioned object storage so issues, PRs, and audit trails survive any forge migration.
