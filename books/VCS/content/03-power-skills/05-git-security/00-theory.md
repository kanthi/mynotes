---
title: Theory
---

# Theory: Signatures Bind a Key to a Hash; History Still Contains Secrets

Git is a content-addressed Merkle DAG: every commit hash is a cryptographic digest (SHA-1 or SHA-256) of its tree hash, parent commit hashes, author/committer metadata, and commit message. That hash guarantees **structural integrity** against accidental bit-rot, but by itself it provides **zero authentication** and **zero confidentiality**. Anyone with push access—or anyone who intercepts an unsigned mirror—can forge `user.name` and `user.email` in any commit, and anything ever committed to a reachable or dangling object remains readable to anyone who clones the repository.

## What Cryptographic Signatures Prove (and What They Do Not)

A signed commit embeds a detached cryptographic signature (OpenPGP, SSH, or X.509/Sigstore) inside the `gpgsig` header of the commit object. The signature covers the entire commit payload—including `tree`, `parent`, `author`, `committer`, and message—*before* the commit hash is computed.

```text
  Commit Object
  ├── tree <sha>          ──┐
  ├── parent <sha>          │
  ├── author Alice          ├──▶ Signed with Private Key ──▶ gpgsig header
  ├── committer Alice       │
  └── message               │
                          ──┘
  All of the above (including gpgsig) ──▶ Hash Function ──▶ Commit ID
```

Because `tree` is included in the signed payload, a valid signature proves:

1. **Possession of the signing key** at the moment the commit object was created.
2. **Exact integrity of the snapshot (`tree`) and lineage (`parent`)** referenced by that commit—no one altered a file or reparented the commit after signing.

However, a signature **does not** prove:

- **That the author is who the `author` header claims**, unless you independently trust the mapping between the signing key and that person's identity (via an `allowedSignersFile`, a verified SSH/GPG key on your Git forge, or an OIDC Fulcio certificate).
- **That the code is safe or reviewed**—only that a specific key signed a specific hash.
- **That the parent commits are signed**—Git does not recursively verify ancestor commits by default. An attacker can rebase an unsigned malicious commit underneath a signed merge commit if branch protection only checks the tip commit (`HEAD`).

> [!IMPORTANT]
> A `Good signature` status in `git log --show-signature` only means the signature mathematically matches a key in your local keyring or `allowedSignersFile`. It does not mean the key belongs to an authorized maintainer unless your verification policy explicitly restricts which keys are trusted for which branches.

## Immutability and the Secret Persistence Problem

Git's object store is append-only during normal operations. Deleting a file in a new commit (`git rm .env && git commit`) removes the file from the **latest tree**, not from the repository:

1. **Historical Trees**: Every prior commit still points to the old `tree` containing the secret blob.
2. **Reflogs and Tags**: Even after `git rebase` or `git commit --amend` creates a new commit without the secret, the original commit remains reachable via `.git/logs/HEAD`, `.git/logs/refs/heads/*`, or remote pull-request refs (`refs/pull/*/head` on GitHub, `refs/merge-requests/*/head` on GitLab).
3. **Dangling Objects and Forks**: Until garbage collection prunes unreferenced objects (and every clone, fork, and CI cache is purged), the raw blob remains recoverable via `git cat-file -p <hash>`.

Therefore, **history rewriting is damage control, not secret revocation**. The moment a credential is pushed to any remote—even a private one—treat it as compromised and rotate it immediately at the provider before rewriting history.

## Defense in Depth Across the Git Lifecycle

Securing a Git repository requires controls at four distinct boundaries, because no single mechanism covers all threats:

| Boundary | Control | Threat Mitigated |
| :--- | :--- | :--- |
| **Pre-commit / Local** | Pre-commit secret scanners (`gitleaks`, `trufflehog`) | Prevents secrets from entering local objects in the first place |
| **Commit / Tag Creation** | SSH / GPG / Sigstore commit & tag signing | Prevents author spoofing and unauthorized history injection |
| **Push / Forge Gate** | Server-side push protection & signature enforcement | Blocks leaked tokens and unsigned commits from reaching protected branches |
| **Post-incident / Audit** | `git-filter-repo`, credential rotation, signed tags, reflog/PR audit | Scrubs leaked data from reachable history and provides verifiable provenance |

Even with all four boundaries active, Git security relies on **key hygiene** (hardware-backed keys or short-lived OIDC tokens rather than unencrypted `~/.ssh/id_ed25519` files) and **branch protection rules** that enforce signature verification on merges, tags, and fast-forwards alike.
