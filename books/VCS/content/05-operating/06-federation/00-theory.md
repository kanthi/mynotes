---
title: Theory
---

# Theory: Git is Already Distributed; Forges are Not

Git's core data model is peer-to-peer: every clone holds a complete, content-addressed Directed Acyclic Graph (DAG) of commits, trees, blobs, and tags. No server has special cryptographic authority over the object store. Yet modern software delivery relies on centralized forges—GitHub, GitLab.com, Bitbucket—that concentrate identity, code review, issue tracking, CI/CD, and package distribution inside a single vendor's relational database.

## The Split Between Git State and Forge State

A repository hosted on a forge is actually two separate systems sharing a URL:

| Layer | Where It Lives | Replication & Portability |
| :--- | :--- | :--- |
| **Versioned Code & History** | Git object database (`objects/`, `refs/heads/*`, `refs/tags/*`) | Fully distributed via `git fetch`, `git push`, and `git bundle` |
| **Collaboration & Governance** | Forge relational database (issues, PR comments, review approvals, branch rules, CI logs, webhooks) | Trapped behind proprietary REST/GraphQL APIs; not replicated by `git clone` |

When you run `git clone --mirror`, you back up only the top row. All institutional memory—why a security exception was approved, which reviewer signed off on a breaking change, and which CI checks passed—remains locked in the forge's database.

## Why Centralization Won—and What It Costs

Centralized forges solved three coordination problems that raw Git left open:

1. **Global discovery and identity**: A single namespace (`forge.example/org/repo`) eliminates the need to exchange SSH host keys, mailing list addresses, or IP endpoints out of band.
2. **Structured review state**: Pull requests and merge requests bind a source branch, a target branch, inline diff comments, and required status checks into one atomic workflow.
3. **Integrated compute**: Ephemeral CI runners execute tests automatically on every push and report pass/fail gates back to branch protection rules.

The operational cost of that convenience is a single point of failure across four dimensions:

- **Availability**: A forge outage halts merges, deployments, and automated dependency updates across every organization on the platform, even though every engineer has the full Git history locally.
- **Access & Lockouts**: Account suspensions, billing errors, or automated abuse false-positives can sever an entire team from its issue tracker, CI secrets, and release artifacts simultaneously.
- **Compliance & Sovereignty**: Export controls, data-residency mandates, or unilateral terms-of-service changes can force emergency migrations under time pressure.
- **Migration Friction**: Moving Git refs takes seconds; moving years of issues, pull requests, and review threads requires fragile API scraping that frequently loses user attribution and timestamps.

## Three Paths Beyond Single-Forge Lock-In

Decentralizing code hosting does not mean abandoning structured collaboration. Current 2025–2026 architectures take three distinct approaches to replicating the bottom row of the table:

1. **Git-native metadata**: Store patches, reviews, and issues inside Git refs themselves (for example, `public-inbox` mailing lists mirrored as Git repos, or Radicle's Collaborative Objects stored under `refs/cobs/*`).
2. **Federated forge protocols**: Connect independent self-hosted forges (such as Forgejo instances) over ActivityPub using the ForgeFed vocabulary so a user on Instance A can star, follow, open issues on, and submit pull requests to a repository on Instance B.
3. **Standardized export/interchange**: Keep collaboration in a self-hosted forge while exporting full project state in an open schema such as the Friendly Forge Format (F3) so moving between forges becomes routine rather than a rewrite.

> [!IMPORTANT]
> True resilience requires separating *where objects are stored* from *who is trusted to author them*. Signed commits and tags (`gpg.format = ssh` or OpenPGP) let any mirror—centralized, federated, or peer-to-peer—serve untrusted bytes that every client verifies locally.
