---
title: Theory
---

# Theory: Tools in a UNIX Pipeline, Not a Platform Product

Most modern code forges are built as **monolithic web platforms**: repositories, issues, code review, CI, and identity live inside a single tightly coupled application whose state is accessible primarily through a browser SPA and vendor-specific REST endpoints. SourceHut (`sr.ht`) applies the UNIX philosophy—small, single-purpose programs communicating over plain-text, standardized protocols—to software collaboration.

## Protocol-First Design vs. Platform-First Design

In a platform-first forge, a pull request is a database record that only exists inside that vendor's PostgreSQL tables. Exporting your Git repository with `git clone --mirror` leaves behind every review comment, CI log, and issue thread.

SourceHut inverts this dependency by anchoring each collaboration primitive in an open, vendor-neutral standard:

| Collaboration Function | Proprietary Forge Primitive | SourceHut Open-Protocol Primitive |
| :--- | :--- | :--- |
| Code submission & review | Web Pull Request / Merge Request | RFC 5322 Email (`git format-patch` / `git send-email`) |
| Discussion threading | Web comment database rows | `Message-ID`, `In-Reply-To`, and `References` email headers |
| Patch-set archival | Vendor JSON export | Standard `mbox` / Maildir files |
| Authentication & delegation | Vendor-specific tokens | OAuth2 + SSH public keys + GraphQL bearer tokens |
| Build specification | Platform-locked YAML syntax | Plain shell scripts inside `.build.yml` on standard Linux/BSD VMs |

Because the review artifact is a self-contained email containing a unified diff, commit message, author metadata, and cryptographic signature (DKIM/PGP), the entire review workflow works offline in local tools (`neomutt`, `aerc`, `b4`, `git am`) and survives even if the hosting server disappears.

## Decoupled Microservices with Independent State

Rather than sharing one database across every feature, SourceHut separates each concern into an independent service (`meta.sr.ht`, `git.sr.ht`, `lists.sr.ht`, `todo.sr.ht`, `builds.sr.ht`, `man.sr.ht`). Each service:

1. **Owns its own PostgreSQL database and schema**: `git.sr.ht` stores repository metadata and ACLs; `lists.sr.ht` stores mailing lists and email threads; `builds.sr.ht` stores build manifests and job logs.
2. **Delegates identity to `meta.sr.ht`**: Services authenticate users via OAuth2 tokens issued by `meta.sr.ht` rather than maintaining duplicate password tables.
3. **Exposes a uniform GraphQL API**: Automation tools such as the `hut` CLI compose cross-service workflows (for example, querying a patch series on `lists.sr.ht` and triggering a build on `builds.sr.ht`) over standard GraphQL queries.

```text
  git send-email / MUA ──(SMTP)──▶ lists.sr.ht ──(mbox / Atom / GraphQL)
                                        │
                                  (OAuth2 / SSO)
                                        │
  git push (SSH/HTTPS) ──────────▶ git.sr.ht ──(webhook)──▶ builds.sr.ht (QEMU VMs)
                                        │
                                   meta.sr.ht (Identity & SSH Keys)
```

## Server-Rendered HTML and Zero Client-Side JavaScript

Every SourceHut web interface renders 100% of its HTML on the server and ships zero client-side JavaScript. This is an engineering choice with concrete operational consequences:

- **Deterministic performance**: Page loads consist of a single HTML document and a small static stylesheet, eliminating hydration waterfalls, bundle compilation, and client-side state desynchronization.
- **Universal client compatibility**: Every workflow—reading diffs, browsing CI logs, triaging `todo.sr.ht` tickets—works identically in Firefox, `lynx`, `w3m`, or `curl`.
- **Reduced attack surface**: Without client-side script execution, entire classes of XSS payloads, supply-chain npm compromises, and browser fingerprinting vectors do not exist.

> [!NOTE]
> Even live-streaming CI logs on `builds.sr.ht` avoid client-side JavaScript by using standard HTTP chunked transfer or simple page refreshes for static snapshots, while raw logs remain fetchable via `curl` or `hut builds logs`.

## Composability in Practice

Because each SourceHut service speaks standard protocols, you can adopt one piece without migrating your entire workflow:
- Host Git repositories on `git.sr.ht` while running CI on self-hosted runners or vice versa.
- Use `lists.sr.ht` as an email review mailing list for a repository mirrored from GitHub or GitLab.
- Run `builds.sr.ht` manifests directly from a local repository via `hut builds submit` without pushing a commit to any remote branch first.
