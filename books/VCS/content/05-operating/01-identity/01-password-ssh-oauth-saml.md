---
title: Password, SSH, OAuth, SAML
---
# Password, SSH, OAuth, SAML

Modern Git hosting platforms authenticate traffic across two distinct channels: interactive web/API sessions and non-interactive Git transport (`git clone`, `git fetch`, `git push`). Understanding how each protocol binds a credential to a principal—and where enterprise SSO boundaries stop—prevents silent access gaps and credential sprawl.

## Protocol Comparison

| Mechanism | Primary Channel | Secret Storage on Client | Revocation & TTL | Enterprise SSO Integration |
| :--- | :--- | :--- | :--- | :--- |
| **Raw Password** | Deprecated everywhere | Plaintext or OS keyring | Manual rotation | Incompatible with MFA/SSO |
| **Fine-Grained PAT** | HTTPS Git + REST/GraphQL | OS keyring / `.git-credentials` | Explicit TTL (7–90 days); per-repo scope | Requires SSO authorization step |
| **SSH Public Key** | SSH Git (`port 22`) | Private key in `~/.ssh/` or hardware token | Key deletion or certificate expiry | SSH CA certs or SSO-gated key registration |
| **OAuth 2.0 / OIDC** | Web, IDE, CLI (`gh`, GCM), CI | Short-lived access + refresh token | Automatic expiry; token revocation | Native IdP federation (PKCE / Workload ID) |
| **SAML 2.0** | Web UI SSO | Browser session cookie | IdP session + SCIM deprovisioning | Primary enterprise web Authn standard |

## Passwords and Fine-Grained PATs

Major platforms (GitHub, GitLab, Bitbucket) no longer accept account passwords for HTTPS Git operations. Instead, HTTPS Git uses **Personal Access Tokens (PATs)** or OAuth tokens passed over HTTP Basic Auth.

- **Classic PATs** grant broad, account-wide scopes (e.g., `repo` grants read/write to every repository the user can access). Avoid them in production.
- **Fine-grained PATs** restrict access to specific repositories, explicit permissions (e.g., `contents: read`, `pull_requests: write`), and mandatory expiration dates.

```bash
# Inspect how Git Credential Manager stores/retrieves HTTPS credentials
git credential fill <<'EOF'
protocol=https
host=github.com
EOF
```

> [!WARNING]
> Never store PATs in `.git/config` remote URLs (`https://token@github.com/org/repo.git`). Any script, submodule, or crash dump that reads `.git/config` exposes the plaintext secret. Always use an OS-backed credential helper (`osxkeychain`, `wincred`, `libsecret`, or Git Credential Manager).

## SSH Public-Key Authentication

SSH authenticates Git transport via asymmetric challenge-response without ever transmitting the private key. On the server side, a single OS user (`git`) accepts all connections; `sshd` invokes `AuthorizedKeysCommand` to look up the incoming public key in the forge's database and spawns a restricted shell (`git-shell` or `gitea serv` / `gitlab-shell`) passing the resolved user ID.

For 2025–2026 deployments, prefer **Ed25519** or hardware-backed FIDO2 keys (**`ed25519-sk`**):

```bash
# Generate a standard Ed25519 key with a strong passphrase
ssh-keygen -t ed25519 -a 100 -C "alice@example.com" -f ~/.ssh/id_ed25519_work

# Generate a hardware-backed FIDO2 resident key (requires YubiKey / security key)
ssh-keygen -t ed25519-sk -O resident -O verify-required -C "alice@example.com"

# Test SSH authentication and inspect the resolved forge username
ssh -T -i ~/.ssh/id_ed25519_work git@git.internal.example
```

## OAuth 2.0 and OIDC

OAuth 2.0 delegates authorization from the forge to a third-party application or CLI tool without sharing long-lived passwords. Modern CLI clients (`gh auth login`, `glab auth login`, Git Credential Manager) use the **Authorization Code Flow with PKCE**, opening a browser for SSO/MFA and receiving a short-lived access token.

In CI/CD, **OIDC Workload Identity Federation** eliminates static cloud secrets altogether: the Git forge signs a short-lived JWT describing the repository, branch, and workflow, and the cloud provider (AWS STS, GCP Workload Identity, Azure AD) exchanges that JWT for temporary IAM credentials.

```bash
# Decode a JWT payload (base64url) locally to inspect OIDC claims without external tools
python3 -c '
import base64, json, sys
payload = sys.argv[1].split(".")[1]
payload += "=" * (-len(payload) % 4)
print(json.dumps(json.loads(base64.urlsafe_b64decode(payload)), indent=2))
' "$ACTIONS_ID_TOKEN"
```

## SAML 2.0 and the "SAML Gap"

SAML 2.0 governs browser-based enterprise Single Sign-On: the Service Provider (Git forge) redirects the user to the Identity Provider (Okta, Entra ID, Keycloak), which returns a signed XML assertion containing the user's `NameID` and group attributes.

A critical operational trap is the **SAML Gap**: authenticating in a browser via SAML does *not* automatically authorize pre-existing SSH keys or PATs for Git transport. Enterprise forges close this gap by requiring users to explicitly **SSO-authorize** each SSH key and PAT for the SAML-enforced organization, binding the credential's validity to an active SAML/SCIM identity.

## Common Failure Modes

- **SAML Clock Skew**: SAML assertions carry strict `NotBefore` and `NotOnOrAfter` timestamps. Even a 2-minute NTP drift between the IdP and a self-hosted Git server causes intermittent `401`/`403` SSO login failures.
- **Mutable `NameID` Mapping**: Binding SAML accounts to email addresses instead of an immutable `objectGUID` or `SubjectID` orphans user accounts and breaks Git attribution whenever an employee changes their name or domain.
- **SSH Agent Forwarding Hijacking**: Running `ssh -A` onto a shared bastion or build host exposes your local `ssh-agent` socket to anyone with root on that host, allowing them to impersonate your Git identity. Use `ProxyJump` (`-J`) instead of agent forwarding.
- **Unscoped OAuth Apps**: Approving third-party OAuth apps that request full `repo` write access when they only need `read:user` creates a lateral-movement vector if that SaaS vendor is breached.
