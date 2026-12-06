---
title: SSH Keys at Scale
---
# SSH Keys at Scale

Static SSH public keys work well for small teams, but they break down as organizations grow to hundreds of engineers and thousands of ephemeral CI runners. Static keys have no built-in expiration, accumulate stale access across laptops, and create operational bottlenecks when `authorized_keys` files or database lookups must handle bursty clone traffic.

## How Git Servers Resolve SSH Keys

On a multi-user Git server, clients always connect as a single OS user (typically `git@host`). The server never creates Linux user accounts per developer. Instead, `sshd` delegates key lookup to an `AuthorizedKeysCommand` binary provided by the forge:

```text
Client (ssh git@host)
  │
  ▼
sshd ──(invokes AuthorizedKeysCommand with key fingerprint)──▶ Forge Key Lookup (Indexed DB / Redis)
  │
  ◀──(returns: command="forge-shell user-42",no-port-forwarding,... <pubkey>)
  │
  ▼
forge-shell receives user-42 + SSH_ORIGINAL_COMMAND ("git-upload-pack 'org/repo.git'")
```

Because `AuthorizedKeysCommand` queries an indexed database or cache rather than scanning a flat `~/.ssh/authorized_keys` file line by line, lookup stays fast at tens of thousands of keys—provided the lookup service itself is cached and resilient.

## SSH Certificate Authorities (SSH CA)

An **SSH Certificate Authority** eliminates per-user public key uploads and manual key rotation. Instead of trusting individual user keys, the Git server trusts a single CA public key (`TrustedUserCAKeys`). Engineers authenticate to their corporate IdP (OIDC/SAML) via a CLI broker (such as Teleport, HashiCorp Vault, or `step-ca`), which issues a short-lived signed SSH certificate valid for 8–24 hours.

### Minimal SSH CA Workflow

```bash
# 1. Generate the offline/vaulted CA signing key (run once by platform team)
ssh-keygen -t ed25519 -f /etc/ssh/vcs_user_ca -C "VCS User CA"

# 2. Sign a developer's public key for 12 hours, binding principal "alice"
ssh-keygen -s /etc/ssh/vcs_user_ca \
  -I "alice@example.com-2026-12-04" \
  -n alice \
  -V +12h \
  ~/.ssh/id_ed25519.pub

# 3. Inspect the resulting certificate (~/.ssh/id_ed25519-cert.pub)
ssh-keygen -L -f ~/.ssh/id_ed25519-cert.pub
```

On the Git server, `/etc/ssh/sshd_config` trusts the CA and restricts allowed principals:

```text
TrustedUserCAKeys /etc/ssh/vcs_user_ca.pub
AuthorizedPrincipalsCommand /usr/local/bin/vcs-principals %u %k
AuthorizedPrincipalsCommandUser nobody
```

When the certificate expires after 12 hours, `git push` fails immediately until the developer re-authenticates with SSO/MFA to mint a fresh certificate. Offboarding a user in the IdP automatically prevents new certificate issuance without touching the Git server's database.

> [!TIP]
> Always restrict SSH certificates on Git servers with `-O no-pty -O no-port-forwarding -O no-agent-forwarding -O no-X11-forwarding` (either in the certificate extensions or in `AuthorizedKeysCommand` output) so a Git credential can never be abused for interactive shell or tunnel access.

## Machine Identities: Deploy Keys vs. Scoped Tokens

Automation (CI/CD runners, Flux/ArgoCD GitOps controllers, release bots) should never borrow a human engineer's SSH key. Choose the narrowest machine identity supported by your platform:

- **Deploy Keys**: SSH keys attached to a *single* repository. Default to **read-only** for CI checkout and GitOps sync; enable write access only for dedicated release automation.
- **GitHub Apps / Project Access Tokens**: Preferred over SSH deploy keys for multi-repo automation in 2025–2026. They issue short-lived, auditable tokens scoped to specific repositories and permissions without managing private SSH key files on runners.

## Common Scale Failure Modes

- **Thundering Herd on `AuthorizedKeysCommand`**: Hundreds of parallel CI jobs cloning simultaneously can overwhelm the forge's internal API if `AuthorizedKeysCommand` makes an uncached HTTP call per SSH handshake. Cache key-to-user lookups in Redis or a local in-memory cache with a short TTL, and prefer shallow clones (`--depth=1`) or HTTPS OIDC tokens in CI.
- **Host Key Drift Behind Load Balancers**: Rebuilding Git SSH containers or scaling pods without sharing a persistent `/etc/ssh/ssh_host_ed25519_key` causes `WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED!` errors across every developer laptop. Store the host key in a secret manager and mount it identically across all SSH frontend replicas.
- **Orphaned Deploy Keys**: Deploy keys without an owner tag, creation date, or expiration accumulate across repositories long after the CI pipeline they served is decommissioned. Audit and prune unused deploy keys quarterly via the platform's API.
