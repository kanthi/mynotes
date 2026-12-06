---
title: Federated Hosting
---

# Federated Hosting

Federated code hosting extends Git's distributed object model to the collaboration layer—issues, pull requests, stars, and user identities—so developers on different servers can collaborate without creating accounts on a single central platform.

## Architecture Models in Production

Three distinct technical approaches define the 2025–2026 federated and decentralized hosting landscape:

| Platform / Protocol | Identity Model | Collaboration State | Transport | Strengths & Trade-offs |
| :--- | :--- | :--- | :--- | :--- |
| **ForgeFed (Forgejo)** | WebFinger + ActivityPub actors (`@user@forge.example`) | Forge SQL DB synchronized via ActivityPub JSON-LD messages | HTTPS (REST/ActivityPub) + Git HTTP/SSH | Familiar web UI; incremental federation; depends on DNS domain continuity |
| **Radicle** | Ed25519 keypairs (`did:key`) | Collaborative Objects (COBs) stored as Git refs (`refs/cobs/*`) | Peer-to-peer gossip + Git smart protocol over QUIC/TCP | Works offline/peer-to-peer; no DNS dependency; smaller ecosystem and CI tooling |
| **SourceHut + `public-inbox`** | Email address + PGP/DKIM/SSH keys | Mailing lists stored in `public-inbox` v2 Git repos | SMTP + Git HTTP/SSH | Battle-tested at kernel scale; zero proprietary lock-in; steeper UX for web-first teams |

## ForgeFed and ActivityPub Federation

ForgeFed is an ActivityPub extension tailored for software forges. Instead of a single database owning all issues and pull requests, each Forgejo (or compatible) instance acts as an ActivityPub server:

- **Actors**: Users, organizations, and repositories are addressable HTTPS URLs discovered via WebFinger (`/.well-known/webfinger`).
- **Signed activities**: Actions such as starring a repository, opening an issue, commenting, or submitting a federated pull request are serialized as JSON-LD activities (`Follow`, `Create`, `Offer`, `Like`) signed with HTTP Signatures.
- **Cross-instance delivery**: When `@alice@forge-a.example` comments on an issue hosted at `forge-b.example/team/app`, `forge-a.example` posts the signed activity to `forge-b.example`'s inbox. `forge-b.example` verifies the signature, stores the comment locally, and fans out notifications to followers on `forge-c.example`.

In Forgejo, federation features are gated behind explicit configuration in `app.ini`:

```ini
[federation]
ENABLED = true
SHARE_USER_STATISTICS = true
MAX_SIZE = 4
```

As of 2025–2026, Forgejo supports federated user/repository discovery, federated stars, and cross-instance issue/pull-request workflows at varying stages of maturity—meaning organizations should verify which activity types are enabled in their target Forgejo release before relying on cross-instance PRs in production.

> [!NOTE]
> Even in a federated ActivityPub forge, Git object transfer still uses standard Git over HTTPS or SSH. ActivityPub carries the *metadata* (the PR reference, diff link, and review comments), while `git fetch` moves the actual commits.

## Radicle: Peer-to-Peer Git Without Servers

Radicle removes the HTTP forge server from the critical path. Every repository is replicated directly between developer nodes and always-on *seed nodes*:

- **Identity (`refs/rad/id`)**: Repository delegates (maintainers) and threshold rules are stored in a signed Git ref inside the repo itself, keyed by `did:key` Ed25519 identities.
- **Collaborative Objects (`refs/cobs/*`)**: Issues and patches are stored as append-only DAGs of JSON operations inside Git refs (`refs/cobs/xyz.radicle.issue/*`, `refs/cobs/xyz.radicle.patch/*`). Fetching a repo replicates both code and discussions in one operation.
- **Gossip & Seeding**: `rad node` connects to peers over encrypted transport, announces updated refs, and syncs repositories you track.

```bash
# Typical Radicle peer-to-peer workflow
rad auth                                # Create or unlock local Ed25519 identity
rad init --name myapp --default-branch main
rad sync --announce                     # Announce repo refs to connected seed nodes
rad patch list                          # Inspect open patches stored in refs/cobs/*
```

## Portable Forge Archives with F3

When full live federation is not required—or when migrating out of a centralized SaaS forge—the **Friendly Forge Format (F3)** provides a vendor-neutral JSON/directory schema covering users, repositories, issues, labels, milestones, comments, and pull requests. Tools such as Forgejo's F3 integration allow teams to export a complete project (Git objects plus collaboration history) and re-import it into another instance without losing review context.
