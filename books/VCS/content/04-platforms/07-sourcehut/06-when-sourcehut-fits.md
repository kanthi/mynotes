---
title: When SourceHut Makes Sense
---

# When SourceHut Makes Sense

Choosing SourceHut (`sr.ht`) is an architectural decision about how a team communicates, runs CI, and manages operational dependencies. Its defaults—email-driven review, zero-JavaScript HTML, and ephemeral QEMU VMs—reward teams whose workflows align with them and create immediate friction for teams expecting a GitHub-like web platform.

## Engineering Signals That Favor SourceHut

SourceHut excels when your project or organization exhibits several of the following characteristics:

- **Systems, kernel, compiler, and infrastructure software**: Projects in C, Rust, Go, Zig, or Linux/BSD tooling naturally produce small, self-contained, reviewable patches. `git send-email` and `b4` scale cleanly to multi-patch series where commit granularity and bisectability matter more than squash-and-merge convenience.
- **Multi-OS, kernel-level, or privileged CI workloads**: Because `builds.sr.ht` provisions real QEMU VMs across Linux distributions and BSDs (Alpine, Debian, Arch, FreeBSD, OpenBSD, NetBSD), it handles workloads that break inside standard Docker containers—such as testing eBPF programs, FUSE filesystems, initramfs images, systemd units, or cross-BSD portability.
- **Strict accessibility and low-bandwidth requirements**: Every page on `sr.ht` renders cleanly in text-mode browsers (`lynx`, `w3m`), screen readers, and high-latency connections without downloading megabytes of JavaScript bundles.
- **Auditability and vendor-neutral exit**: Review history lives in standard RFC 5322 email archives (`mbox`), code lives in bare Git repositories, and CI manifests are plain shell scripts in `.build.yml`. Exporting a project leaves zero proprietary review metadata behind.
- **Scriptable GraphQL automation**: Teams that prefer building bespoke CLI/cron tooling over clicking through web dashboards benefit from uniform GraphQL schemas across `meta`, `git`, `lists`, `todo`, and `builds`.

## Disqualifying Constraints and Anti-Patterns

Do not adopt SourceHut as your primary forge when your environment has hard requirements in any of these areas:

- **Mandatory web-UI compliance gates**: Regulated enterprises requiring SAML/SCIM provisioning, hardware-key-enforced organization roles, mandatory "2 approvals on a web PR before merge", and SOC2 audit trails inside the forge UI will find SourceHut's model misaligned. GitHub Enterprise, GitLab, or Gerrit (see [When Gerrit Fits](../06-gerrit/07-when-gerrit-fits.md)) fit those controls directly.
- **High-velocity product teams with non-CLI contributors**: Designers, technical writers, and product managers who edit docs or review changes exclusively in a browser struggle with mailing-list threads and plain-text diff quoting.
- **Container-native and package-heavy ecosystems**: SourceHut provides no OCI container registry, no npm/PyPI/Maven/Cargo registry, and no built-in dependency vulnerability bot. If your CI/CD pipeline revolves around building multi-arch Docker images and pushing them to an integrated registry, GitLab or Forgejo avoids assembling external services.
- **Unwillingness to operate mail infrastructure (when self-hosting)**: Running hosted `sr.ht` is straightforward, but self-hosting SourceHut requires running multiple interconnected services plus a properly configured MTA with SPF, DKIM, and DMARC so `lists.sr.ht` does not land in spam folders.

> [!IMPORTANT]
> Never force a 50-person web application team onto `git send-email` purely for ideological reasons. If contributors bypass the mailing list by pasting diffs in chat, the review process collapses immediately.

## Hybrid and Bridge Patterns

Many teams adopt parts of SourceHut without migrating their entire organization away from mainstream forges:

1. **Multi-OS VM CI alongside GitHub or Codeberg**: Host primary issue tracking and web PRs on Forgejo/Codeberg or GitHub, mirror `main` to `git.sr.ht`, and use `builds.sr.ht` exclusively for FreeBSD/OpenBSD/NetBSD or kernel-module verification.
2. **Mailing-list authority with read-only web mirrors**: Accept patches on `lists.sr.ht`, push canonical commits to `git.sr.ht`, and push read-only mirrors to GitHub/Codeberg for visibility and CI badges.
3. **GraphQL-driven release pipelines**: Use `hut` and `.build.yml` for reproducible, air-gapped-style VM builds while publishing signed release tarballs to an external object store or static host.

## Decision Matrix

| Criterion | Choose SourceHut | Choose Forgejo / Gitea | Choose GitLab |
| :--- | :--- | :--- | :--- |
| **Team Review Style** | `git send-email` / `b4` | Web PRs + light CLI | Web MRs + approval rules |
| **CI Target Environment** | Bare VMs (Linux + BSD) | Containers / host runners | Containers / Kubernetes |
| **Self-Hosting Complexity** | Medium-High (multi-service + MTA) | Low (single Go binary) | High (Rails + Gitaly + K8s) |
| **Enterprise Compliance** | Minimal (SSH/OAuth2) | Moderate (OIDC/LDAP) | Comprehensive (SAML/RBAC/Audit) |
| **Built-in Package Registry** | None | Yes (OCI, npm, Go, etc.) | Yes (full DevSecOps suite) |

## Adoption Checklist

Before committing a project or team to SourceHut, verify these four operational items:

```bash
# 1. Confirm every active maintainer can send unmangled plain-text patches
git send-email --dry-run -1 HEAD

# 2. Verify b4 can fetch and apply threads from lists.sr.ht
b4 --version

# 3. Validate .build.yml across your target OS images before cutting over CI
hut builds submit .build.yml

# 4. Confirm external registry or release hosting if you ship containers or binaries
```

If step 1 fails due to corporate SMTP restrictions and `hut git send-email` is blocked by proxy policy, resolve mail transport before migrating repositories.
