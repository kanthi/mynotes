---
title: MFA and Hardening
---
# MFA and Hardening

Compromising a single developer or maintainer account on a version control platform exposes source code, CI/CD secrets, and production release pipelines. Hardening a VCS deployment requires phishing-resistant Multi-Factor Authentication (MFA), cryptographic commit verification, least-privilege CI tokens, and continuous audit log monitoring.

## Phishing-Resistant MFA Hierarchy

Not all second factors provide equal protection against modern Adversary-in-the-Middle (AitM) phishing kits:

| Factor Type | Mechanism | Phishing Resistance | Production Suitability |
| :--- | :--- | :--- | :--- |
| **SMS / Voice OTP** | PSTN one-time code | None (SIM-swapping, SS7) | Prohibited for VCS access |
| **TOTP Authenticator** | Shared secret (`HMAC-SHA1`) | Weak (intercepted by AitM reverse proxies) | Fallback only when hardware keys are unavailable |
| **FIDO2 / WebAuthn / Passkeys** | Origin-bound asymmetric challenge | Strong (browser binds signature to exact domain) | **Required standard** for all maintainers and admins |

Enforce MFA at the **organization or enterprise level** rather than leaving it optional per user. Store recovery codes in an enterprise password vault or offline break-glass safe—never in plaintext files or personal cloud notes.

> [!WARNING]
> Browser MFA alone does not protect Git transport if users create long-lived Personal Access Tokens or unencrypted SSH keys. Pair WebAuthn enforcement with short PAT TTLs (30–90 days), SSO authorization for tokens/keys, and hardware-backed `ed25519-sk` SSH keys (`-O verify-required`).

## Cryptographic Commit and Tag Signing

Transport authentication proves *who pushed* to the server; cryptographic signing proves *who authored and approved* the exact commit tree and parent history. In 2025–2026, **SSH commit signing** (`gpg.format = ssh`) has largely replaced GPG for day-to-day engineering because it reuses the developer's existing Ed25519 or FIDO2 key without managing GPG keyrings or keyservers.

### Configuring Local SSH Commit Signing and Verification

```bash
# Configure Git to sign all commits and tags using an SSH key
git config --global gpg.format ssh
git config --global user.signingkey ~/.ssh/id_ed25519.pub
git config --global commit.gpgsign true
git config --global tag.gpgsign true

# Create an allowed_signers file so `git verify-commit` works locally and in CI
echo "alice@example.com $(cat ~/.ssh/id_ed25519.pub)" >> ~/.config/git/allowed_signers
git config --global gpg.ssh.allowedSignersFile ~/.config/git/allowed_signers

# Sign a commit and verify its cryptographic signature
git commit -S -m "chore: enforce signed commits in release pipeline"
git verify-commit HEAD
```

For ephemeral, keyless signing tied to OIDC identity, teams can alternatively deploy **Sigstore `gitsign`**, which embeds short-lived X.509 certificates logged to the Rekor transparency log.

## Network, CI Token, and Audit Hardening

1. **Network Boundaries**: Restrict self-hosted forge admin interfaces (such as GHES port `8443` and port `122`) and enterprise SaaS orgs using **IP allowlists** or **Zero-Trust mTLS proxies** so stolen tokens cannot be replayed from residential or anonymizing IPs.
2. **CI/CD Token Scope**: Set workflow-level `GITHUB_TOKEN` / `CI_JOB_TOKEN` defaults to **read-only**, and pin third-party actions to full 40-character commit SHAs (`uses: actions/checkout@<sha>`) rather than mutable tags (`@v4`).
3. **Audit Log Streaming**: Stream real-time audit events to your SIEM (Splunk, Datadog, Elastic) and alert immediately on high-risk mutations:
   - `protected_branch.destroy` or `repository_ruleset.destroy`
   - `org.add_member` / `team.add_member` (privilege escalation)
   - `user.add_ssh_key` or `personal_access_token.create`
   - `repo.access` (private-to-public visibility changes)

## Common Hardening Failure Modes

- **Break-Glass Lockout**: Enabling strict MFA and IP allowlists without excluding a vaulted break-glass admin account locks administrators out during IdP outages or VPN failures. Maintain at least one hardware-key-protected break-glass account with credentials split across two custodians.
- **Unverified `allowed_signers` Drift**: Committing `.allowed_signers` inside a repository that any `Write` user can edit allows an attacker to add their own key and forge valid signatures. Store `allowed_signers` in a protected branch or an external verified configuration repository.
- **Silent Audit Log Drops**: Relying on a forge's 30-day local audit log retention without streaming to an external SIEM leaves incident responders blind after a breach. Verify SIEM ingestion health and alert on streaming pipeline interruptions.
