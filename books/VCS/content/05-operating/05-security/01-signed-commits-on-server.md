---
title: Signed Commits on the Server
---

# Signed Commits on the Server

Git records `author` and `committer` fields as unverified plain text. Any user with push access can commit under another engineer's name and email, and any attacker who compromises a forge session or CI token can push forged history unless cryptographic signatures are both created by clients and enforced by the server.

## Anatomy of a Signed Git Object

When Git signs a commit, it serializes the raw commit header (tree hash, parent hashes, author, committer) and commit message, generates a detached signature over those bytes, and embeds the signature in a `gpgsig` header inside the commit object. Because the `gpgsig` header is part of the commit's hashed content, the commit's SHA-1/SHA-256 ID covers the signature itself.

Inspecting a signed commit directly from the object database shows the embedded signature block:

```bash
git cat-file -p HEAD
```

```text
tree 4b825dc642cb6eb9a060e54bf8d69288fbee4904
parent 9fceb02d0ae598e95dc970b74767f19372d61af8
author Ada Lovelace <ada@example.org> 1775280000 +0000
committer Ada Lovelace <ada@example.org> 1775280000 +0000
gpgsig -----BEGIN SSH SIGNATURE-----
 U1NIU0lHAAAAAQAAADMAAAALc3NoLWVkMjU1MTkAAAAg...
 -----END SSH SIGNATURE-----

feat: enforce server-side signature verification
```

Annotated tags work similarly: `git tag -s` appends the signature block to the end of the tag object rather than inside a `gpgsig` header. Lightweight tags (`git tag v1.0`) are just pointers and cannot carry signatures.

## Signature Formats in Modern Git

Git supports three native `gpg.format` backends plus external keyless signing via Sigstore:

| Format | `gpg.format` Value | Key Management | Typical Use Case |
| :--- | :--- | :--- | :--- |
| **SSH Signatures** | `ssh` | Existing SSH keys + `allowed_signers` file | Default choice for engineering teams; zero GPG keyring friction |
| **OpenPGP (GPG)** | `openpgp` | GPG keyrings, subkeys, hardware tokens (YubiKey) | Legacy compliance environments and distro maintainers |
| **X.509 / S/MIME** | `x509` | Enterprise PKI / `gpgsm` | Organizations with existing internal X.509 CAs |
| **Sigstore (`gitsign`)** | `x509` (custom `gpg.x509.program`) | Ephemeral OIDC certs via Fulcio + Rekor log | Keyless signing for developers and CI bots without static keys |

SSH signing (introduced in Git 2.34) has largely replaced GPG for day-to-day developer workflows because engineers already provision SSH keys—often backed by hardware security keys (`ed25519-sk`) or SSH agent forwarding.

Configure SSH commit and tag signing locally:

```bash
git config --global gpg.format ssh
git config --global user.signingkey ~/.ssh/id_ed25519.pub
git config --global commit.gpgsign true
git config --global tag.gpgsign true
```

To verify SSH signatures locally or on a server, Git requires an `allowed_signers` file mapping email identities to public keys:

```text
# /etc/git/allowed_signers
ada@example.org namespaces="git" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI...
ci-bot@example.org namespaces="git" ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAJ...
```

Point Git at that trust store and verify a commit:

```bash
git config --global gpg.ssh.allowedSignersFile /etc/git/allowed_signers
git verify-commit HEAD
```

## Why Client-Side Signing Alone Is Insufficient

Enabling `commit.gpgsign = true` on developer laptops protects nothing if the server accepts unsigned commits or commits signed by unverified keys:

1. **Optional enforcement**: A developer on a new machine, an IDE integration, or a compromised script can omit `-S` and push unsigned commits.
2. **Self-signed identity spoofing**: A signature only proves that *some* private key signed the commit. Without binding the public key to an authorized organizational identity on the server, an attacker can generate a fresh keypair with `ada@example.org` in the UID, sign a malicious commit, and push it.
3. **Committer vs author mismatch**: In a merge or cherry-pick workflow, the `committer` (who signs) may differ from the `author`. Server policy must decide whether both or only the committer must match an authorized signer.

## Server-Side Verification via `pre-receive` Hooks

On self-hosted Git servers (bare repositories, Gitolite, or custom SSH/HTTP Git servers), a `pre-receive` hook inspects every incoming commit between the old and new ref tips before any branch reference is updated.

> [!CAUTION]
> Never read `allowed_signers` from inside the repository being pushed (e.g., `.gitsigns` or `.allowed_signers` in the working tree). Any user with push access could add their own key or an attacker's key in the same push. Always store the authoritative `allowed_signers` file on the server outside the repository, synced from your identity provider or key management system.

The following `pre-receive` hook enforces valid SSH signatures for every new commit pushed to protected branches:

```bash
#!/usr/bin/env bash
set -euo pipefail

ALLOWED_SIGNERS="/etc/git/allowed_signers"
ZERO_OID="0000000000000000000000000000000000000000"

verify_commit_range() {
  local range="$1"
  local oid
  while IFS= read -r oid; do
    if ! git -c gpg.ssh.allowedSignersFile="$ALLOWED_SIGNERS" \
         verify-commit "$oid" >/dev/null 2>&1; then
      echo "ERROR: Commit $oid lacks a valid signature from an authorized signer." >&2
      return 1
    fi
  done < <(git rev-list "$range")
}

while read -r old_oid new_oid ref_name; do
  # Allow branch deletion only if other branch protection permits it
  if [ "$new_oid" = "$ZERO_OID" ]; then
    continue
  fi

  # Enforce on main and release branches
  case "$ref_name" in
    refs/heads/main|refs/heads/release/*)
      if [ "$old_oid" = "$ZERO_OID" ]; then
        # New protected branch: check commits not already reachable from other refs
        verify_commit_range "$new_oid --not --all" || exit 1
      else
        verify_commit_range "${old_oid}..${new_oid}" || exit 1
      fi
      ;;
  esac
done
```

Two details matter in production hooks:

- **Use `git -c gpg.ssh.allowedSignersFile=...`** directly in the hook so repository-local `config` cannot override the trust store.
- **Check `--not --all` for new branches**: Otherwise a newly created `release/v2.0` branch would re-verify the entire historical DAG back to the root commit, failing on ancient unsigned commits or expired keys.

## Forge-Level Enforcement

Managed and self-hosted Git forges implement server-side verification natively and tie signatures to registered user accounts:

- **GitHub**: Repository **Rulesets** (preferred over legacy branch protection) provide the **Require signed commits** rule. GitHub verifies GPG, SSH, and S/MIME keys uploaded to a user's account and marks commits pushed via the web UI or merged via the API using GitHub's `web-flow` GPG key. Enable **Vigilant Mode** in user/org settings so commits signed by an unrecognized key or mismatched email display as `Unverified` rather than neutral.
- **GitLab**: Under **Settings > Repository > Push Rules**, enable **Reject unsigned commits** and **Check whether the commit author is a GitLab user**. GitLab Enterprise also supports X.509 CRL checking and SSH key verification against user profiles.
- **Forgejo / Gitea**: Branch protection supports **Require Signed Commits**, checking against GPG/SSH keys registered in the user database and rejecting unsigned pushes or web merges that lack a server signing key.

> [!NOTE]
> When a forge performs a **Squash and merge** or **Rebase and merge** via the web UI, the forge creates brand-new commit objects. Because the forge does not possess the developer's private key, the resulting commits on `main` are signed by the forge's own signing key (e.g., `GitHub <noreply@github.com>`), not the developer's key. Ensure your audit and compliance policies explicitly account for forge-signed merge commits.

## Automation, CI Bots, and Keyless Signing

Automated dependency updates, release-please bots, and version-bump commits often break strict signed-commit rules if bots use raw `git commit` with a Personal Access Token (PAT).

Production options for automated commits:

1. **GitHub App / Forge API commits**: Creating commits via the GitHub GraphQL `createCommitOnBranch` mutation or Contents API causes the forge to sign the commit automatically with its verified `web-flow` key, avoiding local private key management.
2. **Dedicated bot SSH signing key**: Generate an Ed25519 keypair stored in your secrets manager (Vault, AWS Secrets Manager), register the public key to the bot's forge account or `allowed_signers`, and rotate it on a fixed schedule.
3. **Keyless signing with `gitsign`**: In OIDC-capable CI environments, `gitsign` requests a short-lived certificate bound to the CI job's OIDC identity (`https://token.actions.githubusercontent.com`) and logs the signature in Rekor. Downstream verifiers check the Rekor transparency log entry and certificate SAN (`Issuer` + `Subject`) instead of maintaining static public keys.

## Failure Modes and Operational Traps

- **Key rotation breaking historical verification**: If you delete an employee's SSH or GPG key from `allowed_signers` when they leave, `git verify-commit` against older commits signed by that user will fail. Use `valid-after` and `valid-before` timestamps in `allowed_signers` (or GPG key expiration/revocation timestamps combined with a trusted signature timestamp) rather than deleting historical keys outright.
- **Merge queues and rebases stripping signatures**: Local `git rebase` recreates commits and drops original signatures unless the engineer re-signs every rebased commit (`commit.gpgsign = true`). Merge queues on forges solve this by creating the final merge commit server-side with the forge's key.
- **Shallow clones in CI**: Running `git verify-commit` inside a CI job with `fetch-depth: 1` succeeds for `HEAD`, but verifying a PR commit range (`origin/main..HEAD`) fails if the merge base is missing.
- **Unverified `committer` vs `author` spoofing**: GitHub's "Verified" badge validates the **committer** signature. If an attacker takes a legitimate signed commit or signs a commit where `author` is set to the CTO while `committer` is the attacker, the commit shows as `Verified` unless policy checks that `author` and `committer` match or reviewers inspect both fields.
