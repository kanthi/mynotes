---
title: SourceHut Compared
---

# SourceHut Compared

SourceHut (`sr.ht`) diverges from GitHub, GitLab, Gitea/Forgejo, and Gerrit at the protocol and UI layer before any feature comparison begins. Mainstream forges model collaboration as mutable branches, web-rendered pull requests, and container-based CI triggered by webhooks. SourceHut models collaboration as immutable Git objects, email patchsets over plain text, server-rendered HTML with zero mandatory JavaScript, and ephemeral virtual machines for CI.

## Architectural and Workflow Comparison

| Dimension | SourceHut (`sr.ht`) | GitHub | GitLab | Gitea / Forgejo | Gerrit |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Primary Review Unit** | Email patchset (`lists.sr.ht`) | Web Pull Request | Web Merge Request | Web Pull Request | `Change-Id` patchset |
| **Web Frontend** | Server-rendered HTML, no JS | React / SPA + server | Vue / Rails monolith | Go templates + light JS | Polymer / Lit Web UI |
| **Service Topology** | Decoupled microservices | Proprietary cloud / GHES | Rails + Gitaly + Sidekiq | Single Go binary | Single JVM process |
| **CI Execution Model** | Ephemeral QEMU VMs | Containers + hosted VMs | Containers / Kubernetes | Actions-compatible runners | External (Zuul / Jenkins) |
| **Primary API** | GraphQL per service | REST + GraphQL | REST + GraphQL | REST (GitHub-like) | REST + SSH CLI |
| **Core License** | AGPLv3 | Proprietary | Open-core (MIT / EE) | MIT (Gitea) / GPLv3+ (Forgejo) | Apache 2.0 |

## Contribution Model: Email Patchsets vs. Web Pull Requests

Web pull requests couple code review to a single forge's database. Comments, review states, and merge metadata live inside proprietary or instance-local tables. Cloning the Git repository does not clone the review history.

SourceHut separates code hosting (`git.sr.ht`) from code review (`lists.sr.ht`). Contributors generate patches with `git format-patch` and send them to a mailing list with `git send-email`. Every review comment is an RFC 5322 email message with `In-Reply-To` and `References` headers.

```text
Contributor                          lists.sr.ht                         Maintainer
    |                                     |                                   |
    |-- git send-email (v1 patchset) ---->|                                   |
    |                                     |-- archives + delivers email ----->|
    |<-- inline reply (review feedback) --|<-- MUA reply (plain text) --------|
    |-- git send-email -v2 -------------->|                                   |
    |                                     |-- archives v2 ------------------->|
    |                                                                         |-- b4 am / git am
    |                                                                         |-- git push origin main
```

This model trades onboarding convenience for tooling independence:

- **Offline and editor-native review**: Maintainers read and reply to diffs in `mutt`, `aerc`, `neomutt`, or Emacs `notmuch` without touching a browser.
- **Standardized patch revisioning**: Series updates carry `[PATCH v2 1/4]` subjects and cover letters (`[PATCH v2 0/4]`), preserving rationale directly in commit messages via `git am`.
- **No fork clutter**: Contributors do not need to maintain a server-side fork or push temporary branches to a remote just to propose a three-line fix.

By contrast, Gerrit (see [What Gerrit Is](../06-gerrit/01-what-gerrit-is.md)) keeps review inside Git refs (`refs/changes/*`) using a `Change-Id` trailer and enforces linear, per-commit review through a web UI, whereas GitHub, GitLab, and Gitea/Forgejo center on branch-level pull requests.

> [!NOTE]
> SourceHut also supports GitHub-style web patch submission (`git.sr.ht` "Prepare a patchset" UI) and `hut git send-email` helpers so occasional contributors do not need a working local SMTP relay to send a single patch.

## Service Topology vs. Monoliths and Single Binaries

Each SourceHut component is an independent web service written in Python (Flask/SQLAlchemy) or Go, backed by PostgreSQL and Redis/webhooks, and unified by `meta.sr.ht` for OAuth2 identity and SSH key distribution. See [The sr.ht Suite](02-srht-suite.md) and [Architecture](03-architecture.md) for service boundaries.

- **Compared to Gitea/Forgejo**: Gitea and Forgejo compile into a single Go binary that serves Git, web UI, issues, packages, and actions runner coordination from one process. Self-hosting Forgejo takes minutes; self-hosting all of SourceHut requires deploying and wiring multiple services (`meta`, `git`, `lists`, `todo`, `builds`, `man`, `paste`) behind a reverse proxy and an MTA (such as Postfix or OpenSMTPD).
- **Compared to GitLab**: GitLab splits into Rails, Workhorse, Gitaly, Sidekiq, PostgreSQL, Redis, and optional container registries, consuming several gigabytes of RAM at idle. SourceHut's multi-service footprint is far lighter in memory and CPU because it avoids heavy frontend asset pipelines, Elasticsearch indexing, and background SaaS telemetry, though it demands more Linux mail-server literacy from its operator.

## CI/CD: Ephemeral VMs vs. Container Runners

Most modern forges default to Docker or OCI containers for CI jobs. Containers start fast, but they share the host kernel, struggle with kernel module testing, BSD/non-Linux targets, nested virtualization, and privileged filesystem operations (`mount`, `losetup`, `btrfs`).

`builds.sr.ht` provisions a fresh QEMU virtual machine for every build manifest (`.build.yml`). Supported images include Alpine, Debian, Ubuntu, Fedora, Arch Linux, FreeBSD, OpenBSD, and NetBSD.

```yaml
image: alpine/edge
packages:
  - go
  - git
sources:
  - https://git.sr.ht/~example/service
tasks:
  - test: |
      cd service
      go test -race ./...
```

Key operational differences from GitHub Actions or GitLab CI:

- **No implicit workspace checkout**: Repositories listed in `sources:` are cloned explicitly, and tasks `cd` into them.
- **Interactive SSH debugging**: When a build fails, `builds.sr.ht` keeps the VM alive briefly so you can attach directly via SSH (`ssh <job-id>@builds.sr.ht` or `hut builds ssh`) to inspect the live environment.
- **Strict resource boundaries**: SourceHut does not offer a marketplace of third-party reusable actions, built-in OCI container registries, or multi-stage DAG visualization pipelines. Complex release matrices must be driven by shell scripts or external orchestration.

## API Surface and Automation

GitHub, GitLab, and Forgejo expose broad REST APIs alongside webhooks and official CLI tools (`gh`, `glab`, `tea`). SourceHut standardizes its newer automation surface on **GraphQL** endpoints per service (`git.sr.ht/query`, `todo.sr.ht/query`, `builds.sr.ht/query`, `meta.sr.ht/query`), paired with the official `hut` CLI.

Because the web UI has no client-side JavaScript framework, page loads are fast and curl-friendly, and GraphQL queries allow exact field selection without over-fetching. However, third-party SaaS integrations (Renovate, Dependabot, Jira connectors, Terraform providers) rarely support SourceHut natively out of the box.

## Licensing and Sustainability

SourceHut is licensed under the **AGPLv3** with zero proprietary "Enterprise Edition" feature gating. Its hosted SaaS (`sr.ht`) requires a paid subscription to create repositories, mailing lists, or run builds (with free read/contribution access for everyone), aligning revenue directly with infrastructure costs rather than investor-subsidized growth or open-core upsells. Compare this with GitLab's open-core model (see [Operations and Licensing](../03-gitlab/04-operations-and-licensing.md)) and the Gitea/Forgejo governance split (see [Comparison](../04-gitea-and-forgejo/03-comparison.md)).

## Common Comparison and Migration Failure Modes

- **Underestimating email deliverability**: Teams migrating from GitHub PRs to `lists.sr.ht` often hit `git send-email` rejections caused by corporate SMTP relays rewriting line endings, stripping headers, or failing DMARC/DKIM alignment.
- **Expecting built-in artifact and container registries**: SourceHut intentionally omits Docker registries, npm/PyPI/Maven package hosting, and dependency vulnerability scanners. Teams must pair it with external registries or self-hosted equivalents.
- **Treating `.build.yml` like GitHub Actions**: Attempting to port multi-hundred-line Actions workflows full of third-party `uses:` plugins fails immediately; `.build.yml` expects self-contained shell scripts inside clean OS images.
- **Ignoring web-accessibility vs. onboarding friction**: While zero-JS pages make SourceHut accessible to screen readers, terminal browsers, and low-bandwidth connections, contributors unfamiliar with `git format-patch` face a steeper first-PR curve unless maintainers accept web-submitted patches or provide clear `CONTRIBUTING.md` commands.
