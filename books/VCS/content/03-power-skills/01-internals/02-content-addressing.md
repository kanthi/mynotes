---
title: Content Addressing — SHA-1, SHA-256, and the Git 3.0 Switch
---

# Content Addressing — SHA-1, SHA-256, and the Git 3.0 switch

For two decades, every object ID in Git has been a 160-bit SHA-1 digest (40 hexadecimal characters). Practical SHA-1 collision attacks forced the Git project to build collision-hardened SHA-1, standardize a 256-bit SHA-256 object format, and plan the default transition for **Git 3.0**.

## Why SHA-1 Became Insufficient

In 2017, the SHAttered attack demonstrated two distinct PDFs with identical SHA-1 hashes. By 2020, chosen-prefix SHA-1 collision attacks dropped below $50,000 in compute cost. If an attacker can craft two different `blob` or `tree` objects with the same SHA-1 OID, they could sneak malicious code past a reviewed commit hash or poison a shared cache.

Git responded in two stages:

1. **Hardened SHA-1 (`sha1dc`)**: Since Git 2.13, Git computes SHA-1 using Marc Stevens's collision-detection library by default. If an object exhibits cryptanalytic collision signatures (such as SHAttered's dual-PDF blocks), `git hash-object` and `git index-pack` abort immediately instead of accepting the object.
2. **SHA-256 Object Format**: Introduced experimentally in Git 2.29 and declared production-ready in Git 2.42+, SHA-256 replaces 160-bit digests with 256-bit (64-character hex) digests, eliminating collision feasibility.

## Initializing and Inspecting a SHA-256 Repository

You can create a SHA-256 repository today with `--object-format=sha256`:

```bash
mkdir sha256-demo && cd sha256-demo
git init -b main --object-format=sha256
echo "hello sha256" > README.md
git add README.md
git commit -m "init: sha256 repository"

# Inspect the 64-character commit OID and config extensions
git rev-parse HEAD
cat .git/config
```

```text
b7f8c3a1d9e04f2a6c8e1b3d5f7a9c0e2b4d6f8a0c1e3b5d7f9a1c3e5b7d9f01
[core]
	repositoryformatversion = 1
	filemode = true
	bare = false
	logallrefupdates = true
[extensions]
	objectformat = sha256
```

Notice two critical fields in `.git/config`:
- `repositoryformatversion = 1`: Signals that older Git clients (or custom parsers) must understand every key under `[extensions]`.
- `extensions.objectformat = sha256`: Tells Git to hash all `blob`, `tree`, `commit`, and `tag` objects with SHA-256 and store 32-byte binary OIDs inside `tree` objects and `.idx` pack indexes.

> [!NOTE]
> A SHA-256 repository cannot directly mix SHA-1 and SHA-256 objects in the same commit graph. Every `tree` and `commit` stores fixed-width 32-byte (SHA-256) or 20-byte (SHA-1) binary references.

## Interoperability and the Git 3.0 Transition

Because millions of existing repositories, CI scripts, and hosting forges use SHA-1, Git cannot flip a global switch overnight without breaking collaboration. The Git 3.0 roadmap (2025–2026) pairs SHA-256 with `reftable` as the planned default for newly initialized repositories while providing **bidirectional SHA-1/SHA-256 interoperability**.

### `extensions.compatObjectFormat`

Modern Git (2.45+) supports `extensions.compatObjectFormat` to maintain a parallel mapping between a repository's native SHA-256 OIDs and legacy SHA-1 OIDs:

```bash
# Configure a SHA-256 repository with SHA-1 compatibility mapping
git config extensions.compatObjectFormat sha1
```

With `compatObjectFormat` enabled:
- Every object written locally gets both a SHA-256 OID and a mapped SHA-1 OID stored in a loose/pack OID-mapping table (`loose-object-idx` / pack index mappings).
- A SHA-256 local repository can `git fetch` from and `git push` to a SHA-1 remote over the wire protocol by translating commit, tree, and blob OIDs at the transport boundary.

### Ecosystem Readiness in 2025–2026

- **GitLab** supports SHA-256 repositories natively in production.
- **GitHub** and many CI/CD integrations have historically assumed 40-character hex OIDs; always verify forge support before converting shared production repositories to SHA-256.
- **Submodules & tooling**: Scripts, webhooks, and linters must accept both 40-char and 64-char hex hashes.

## Failure Modes and Migration Hazards

- **Hardcoded 40-character SHA regexes**: Build scripts, Git hooks, and deployment manifests that match `[0-9a-f]{40}` silently fail or reject commits in SHA-256 repositories. Update validation patterns to `([0-9a-f]{40}|[0-9a-f]{64})`.
- **Unplanned mixed-format remotes**: Pushing a SHA-256 repository to a SHA-1-only server without `compatObjectFormat` fails during capability negotiation (`fatal: mismatched algorithms: client sha256; server sha1`).
- **Breaking existing signed commits**: Converting an existing SHA-1 history to SHA-256 (`git fast-export` / `git fast-import`) rewrites every commit and tree OID. Existing GPG/SSH commit signatures become invalid under the new hashes and must be re-signed or archived.
