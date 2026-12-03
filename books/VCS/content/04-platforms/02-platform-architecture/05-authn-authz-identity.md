---
title: Authn, Authz, and Identity
---

# Authn, Authz, and Identity

Git's wire protocol has no built-in notion of users, roles, or access control lists. It assumes the transport layer—SSH or HTTPS—has already authenticated the caller, and delegates authorization to the server process invoked after transport establishment. A Git hosting platform must unify authentication, authorization, and identity attribution across three distinct entry points: the Web/API tier, Smart HTTP Git traffic, and SSH Git traffic.

## Authentication Across Transports

### SSH Authentication Without OS User Sprawl

Creating a Linux account for every platform user fails at scale and violates least privilege. Instead, platforms route all SSH Git connections through a single unprivileged service user (typically `git`):

1. The client connects as `git@forge.example.com` and presents an SSH public key or SSH certificate.
2. OpenSSH (or a custom Go SSH server such as Gitea's built-in SSH daemon or `gitlab-sshd`) invokes `AuthorizedKeysCommand` with the user and key fingerprint, querying the platform database or an in-memory cache.
3. The lookup returns an `authorized_keys` line with strict restrictions and a forced command:

```text
command="/usr/local/bin/forge-shell key-4821",no-port-forwarding,no-X11-forwarding,no-agent-forwarding,no-pty ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI...
```

4. `forge-shell` parses `SSH_ORIGINAL_COMMAND` (which must be `git-upload-pack '<repo>'` or `git-receive-pack '<repo>'`), calls the platform's internal authorization API with `key-4821` and the target repository path, and either executes the Git command or exits with a permission error.

### SSH Certificates vs. Static Public Keys

In enterprise environments, static SSH keys create revocation lag and rotation overhead. **SSH certificates** signed by an internal Certificate Authority (CA) solve both:

- The SSH daemon trusts a single CA public key (`TrustedUserCAKeys`).
- Developers obtain short-lived certificates (e.g., 8–24 hours) via OIDC login (`step ssh login` or Vault SSH).
- The certificate embeds the user principal and `force-command` or `source-address` constraints, eliminating per-user key database lookups during `sshd` handshake.

### HTTP, OIDC, and Workload Identity

Smart HTTP Git traffic (`git clone https://...`) and REST/GraphQL API calls rely on bearer tokens, OAuth 2.1, or Personal Access Tokens (PATs). Best practices for 2025–2026 production deployments enforce:

- **Fine-grained, scoped PATs with mandatory expiration**: Replacing legacy "full-repo" tokens with repository-scoped, read/write-separated tokens capped at 90–365 days.
- **OIDC workload identity for CI/CD**: Instead of storing long-lived deploy tokens in CI variables, runners exchange short-lived platform-issued OIDC JWTs (containing `sub`, `repository`, `ref`, and `environment` claims) for ephemeral cloud or registry credentials.
- **IdP-backed sessions**: SAML 2.0 or OIDC for browser login, paired with WebAuthn/FIDO2 MFA enforced at the IdP or platform boundary.

## Authorization Models

Authentication answers *who* is calling; authorization answers *whether* they may read a repository, push to a specific branch, or approve a change.

### Coarse-Grained vs. Ref-Level Authorization

- **Repository RBAC**: Standard roles (`Guest`, `Reporter`, `Developer`, `Maintainer`, `Owner`) map to read, write, admin, and billing capabilities.
- **Branch and tag protection**: Enforced inside the server-side `pre-receive` / `update` hook—not by `sshd` or NGINX, which only see the repository path. When a user runs `git push origin main`, the `pre-receive` hook receives `<old-oid> <new-oid> refs/heads/main`, queries the authorization service with the authenticated user ID, and rejects direct pushes or force-pushes if `main` is protected.
- **Path-level and approval rules (`CODEOWNERS`)**: Git itself cannot restrict read access to a single directory inside a repository (cloning transfers the reachable object graph). Platforms enforce write governance at merge time by requiring approvals from designated owners before the server advances the protected ref.

> [!IMPORTANT]
> Never treat `CODEOWNERS` or branch protection as a confidentiality boundary. Anyone with read access to a repository can inspect its full history and all branches present in the object database. Confidential code belongs in a separate repository.

## Identity Mapping and Cryptographic Commit Attribution

A common source of confusion is that **Git commit author metadata is unverified user input**. Any developer with push access can run:

```bash
git config user.name "Alice Admin"
git config user.email "alice@company.com"
git commit -m "backdoor"
```

When pushed, the platform records the push event under the authenticated SSH/HTTPS user, while `git log` displays `Alice Admin`. Platforms close this gap through two mechanisms:

1. **SCIM provisioning and email verification**: Identity Providers (Okta, Microsoft Entra ID, Keycloak) synchronize user lifecycle (create, group membership, deprovision) via SCIM 2.0. Platforms link commits to user avatars only when the committer email is verified on that account.
2. **Cryptographic commit and tag signing**: Enforcing SSH-signed (`gpg.format = ssh`) or GPG-signed commits via push rules or branch protection ("Require signed commits").

### Runnable Example: SSH `AuthorizedKeysCommand` and Commit Verification

Below is a minimal, runnable demonstration of (1) how an `AuthorizedKeysCommand` helper restricts SSH sessions, and (2) how to sign and verify commits with SSH keys locally:

```bash
# 1. Create a temporary SSH signing key and allowed_signers file
mkdir -p /tmp/git-auth-demo && cd /tmp/git-auth-demo
ssh-keygen -t ed25519 -N "" -f ./dev_signing_key -C "dev@example.com"
echo "dev@example.com $(cat ./dev_signing_key.pub)" > ./allowed_signers

# 2. Initialize a repo and configure SSH commit signing
git init repo && cd repo
git config user.name "Dev User"
git config user.email "dev@example.com"
git config gpg.format ssh
git config user.signingkey /tmp/git-auth-demo/dev_signing_key.pub
git config gpg.ssh.allowedSignersFile /tmp/git-auth-demo/allowed_signers

echo "release=1" > app.conf
git add app.conf
git commit -S -m "chore: initial signed config"

# 3. Verify the cryptographic signature against allowed_signers
git log --show-signature -1
```

In production, `sshd_config` pairs a dedicated lookup binary with `AuthorizedKeysCommandUser`:

```text
Match User git
    AuthorizedKeysCommand /usr/local/bin/forge-authorized-keys %u %t %k
    AuthorizedKeysCommandUser forge-auth
    AuthenticationMethods publickey
    PasswordAuthentication no
```

## Failure Modes and Mitigations

| Failure Mode | Root Cause | Mitigation |
| :--- | :--- | :--- |
| Orphaned access after employee offboarding | SCIM disabled user login, but long-lived PATs or deploy keys remained active | Revoke all user PATs and personal SSH keys atomically on SCIM `active=false`; use organization-owned service accounts for automation |
| `sshd` timeouts during CI clone bursts | `AuthorizedKeysCommand` queries primary SQL database synchronously on every SSH connection | Cache key-fingerprint-to-user mappings in Redis/memory with short TTL, or adopt SSH certificates |
| Spoofed commit authorship in audit trails | Unsigned commits accepted on protected branches | Enable "Require signed commits" on protected branches and enforce push-rule checks matching committer email to the authenticated pusher |
| Force-push bypasses review | Race condition or overly broad maintainer permissions on `main` | Disable force-pushes globally on default branches and separate merge rights from administrative bypass |
