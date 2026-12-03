---
title: Signed Commits and Tags
---

# Signed Commits and Tags

Git supports three cryptographic signing backends: **SSH keys** (added in Git 2.34, now the default recommendation for most engineering teams), **OpenPGP/GPG**, and **X.509 / Sigstore (`gitsign`)** for keyless OIDC-backed signing. Choosing a backend and configuring verification properly ensures that commit and tag provenance survives beyond a single developer's laptop or a single Git forge's web UI.

## Choosing a Signing Backend

| Backend | Key Lifecycle | Hardware Support | Verification Trust Anchor | Best Fit |
| :--- | :--- | :--- | :--- | :--- |
| **SSH (`ssh`)** | Long-lived or SSH CA certs | YubiKey / FIDO2 (`ed25519-sk`), 1Password/ssh-agent | `allowedSignersFile` | Developer workstations and release tags |
| **OpenPGP (`gpg`)** | Long-lived primary + subkeys | YubiKey OpenPGP applet | Local GPG keyring / WKD | Legacy OSS ecosystems, Linux distros |
| **Sigstore (`x509` / `gitsign`)** | Ephemeral 10-minute certs via OIDC | Not needed (OIDC + Rekor transparency log) | Fulcio root + Rekor log | CI/CD bots, cloud dev environments, zero-key-management orgs |

## SSH Commit and Tag Signing (Recommended Default)

SSH signing uses standard `ssh-keygen -Y sign` under the hood, eliminating `gpg-agent` pinentry failures and key-expiration headaches.

### 1. Generate or Select a Hardware-Backed Key

For production signing keys, prefer a FIDO2/WebAuthn resident key (`ed25519-sk`) or an agent-managed Ed25519 key:

```bash
# Standard Ed25519 key (use a strong passphrase)
ssh-keygen -t ed25519 -C "alice@example.com" -f ~/.ssh/id_ed25519_signing

# Or hardware-backed FIDO2 key (requires YubiKey / security key touch)
ssh-keygen -t ed25519-sk -O resident -C "alice@example.com" -f ~/.ssh/id_ed25519_sk_signing
```

### 2. Configure Git for SSH Signing

```bash
git config --global gpg.format ssh
git config --global user.signingkey ~/.ssh/id_ed25519_signing.pub

# Sign every commit and annotated tag automatically
git config --global commit.gpgsign true
git config --global tag.gpgsign true
```

> [!TIP]
> If your SSH key lives in an agent (such as `ssh-agent`, 1Password, or hardware forwarding) rather than a file on disk, set `user.signingkey` to the literal public key string (`key::ssh-ed25519 AAAA...`) so Git passes it directly to `ssh-keygen` via the agent.

### 3. Configure Local Verification (`allowedSignersFile`)

Signing is half of the workflow; **verifying** signatures locally requires mapping email addresses to trusted public keys in an `allowedSignersFile`:

```bash
# Point Git to your team's allowed signers file
git config --global gpg.ssh.allowedSignersFile ~/.config/git/allowed_signers
```

Each line in `~/.config/git/allowed_signers` uses the format `<principal> namespaces="git" <key-type> <base64-pubkey>`:

```text
alice@example.com namespaces="git" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExampleAlicePublicKeyDataHere
bob@example.com namespaces="git" sk-ssh-ed25519@openssh.com AAAAInNrLXNzaC1lZDI1NTE5QG9wZW5zc2guY29tAAAA...
```

Commit a repository-level `.allowed_signers` file in your repo (verified via code review and protected branch rules) so CI pipelines and teammates can run `git verify-commit` and `git verify-tag` deterministically without relying on GitHub or GitLab APIs.

## Keyless Signing with Sigstore (`gitsign`)

Managing long-lived private keys on ephemeral CI runners or cloud workspaces creates key-sprawl risk. `gitsign` replaces static keys with short-lived X.509 certificates issued by Sigstore's Fulcio CA after an OIDC login, anchored to the immutable Rekor transparency log:

```bash
git config --global gpg.format x509
git config --global gpg.x509.program gitsign
git config --global commit.gpgsign true
```

In CI/CD (for example, GitHub Actions with `id-token: write`), `gitsign` authenticates via ambient OIDC credentials with zero secrets stored in the runner. Verification checks both the Fulcio certificate chain and the Rekor inclusion proof at the commit's timestamp.

## Signing and Verifying Releases

Signing individual commits proves authorship during development; signing **annotated tags** (`v2.4.0`) anchors release artifacts to an immutable commit hash:

```bash
# Create a signed annotated tag (never use lightweight tags for releases)
git tag -s v2.4.0 -m "Release v2.4.0"

# Verify a tag's cryptographic signature and print the tagger/key info
git verify-tag v2.4.0

# Verify a commit range before merging a release branch
git log --show-signature main..release/v2.4.0
```

In automated release pipelines, fail the build if `git verify-tag` exits non-zero or if the tip commit is unsigned:

```bash
# Enforce signed tag verification in CI (exits non-zero on bad/missing signature)
git verify-tag --raw v2.4.0
```

## Common Failure Modes

### Rebase and Cherry-Pick Strip Signatures

`git rebase`, `git cherry-pick`, and `git commit --amend` create **new** commit objects with new parent hashes and timestamps. Because the old `gpgsig` header no longer matches the new payload, Git strips the original signature. If `commit.gpgsign = true` is set, Git re-signs the rewritten commits with *your* key—meaning a maintainer rebasing a contributor's PR becomes the signer of the rebased commits.

### Forge Web-UI Merges vs. Local Signatures

When you click "Squash and merge" or "Rebase and merge" on GitHub or GitLab, the forge creates a new commit signed by the **forge's own signing key**, not the author's key. If your compliance policy requires end-to-end developer signatures on `main`, enforce **fast-forward-only** or **merge-commit with signed local merges** and disable web-UI squashing.

### Key Rotation Invalidates Old Verification Unless Retained

If you delete Alice's old public key from `allowed_signers` when she rotates to a new YubiKey, `git verify-commit` on last year's release commits will fail. Keep retired keys in `allowed_signers` with validity intervals (`valid-before="YYYYMMDDHHMMSS"`) or mark compromised keys as revoked rather than deleting historical entries:

```text
alice@example.com namespaces="git",valid-before="20260101000000" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOldKey...
alice@example.com namespaces="git",valid-after="20260101000000" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAINewKey...
```
