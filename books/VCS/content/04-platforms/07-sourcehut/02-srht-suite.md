---
title: The sr.ht Suite
---

# The sr.ht Suite

SourceHut is not a single binary; it is a suite of independent, interoperable web services hosted on dedicated subdomains (`*.sr.ht`) and unified by `meta.sr.ht` identity and the `hut` CLI. You can use the entire suite together or adopt individual services alongside existing infrastructure.

## Core Services

### `meta.sr.ht`: Identity, SSH Keys, and Tokens

`meta.sr.ht` is the single control plane for user accounts, OAuth2 applications, personal access tokens, SSH public keys, PGP keys, and billing. Every other `sr.ht` service validates sessions and GraphQL bearer tokens against `meta.sr.ht`.

### `git.sr.ht`: Git Hosting and Mirrors

`git.sr.ht` provides bare Git repository hosting over SSH (`git@git.sr.ht:~user/repo`) and smart HTTPS (`https://git.sr.ht/~user/repo`). Key features include:
- **Namespace model**: Repositories live under `~username/repo-name` rather than nested organization hierarchies.
- **Mirroring and webhooks**: Built-in push/pull mirror support and GraphQL webhooks for notifying downstream CI or backup servers.
- **Zero-JS code browsing**: Syntax-highlighted source trees, commit diffs, blame views, and raw patch downloads (`/commit/<sha>.patch`).

### `lists.sr.ht`: Mailing Lists and Patch Tracking

`lists.sr.ht` hosts public and private mailing lists with full SMTP/LMTP delivery, web-accessible `mbox` archives, and **patchset awareness**. When a contributor sends a `[PATCH v2 1/3]` series via `git send-email`, `lists.sr.ht` automatically:
- Groups all patches in the series into a single unified web view.
- Tracks subsequent revisions (`v1` -> `v2` -> `v3`) and review replies (`Reviewed-by:`, `Acked-by:`).
- Provides a one-line `curl <patchset-url>.mbox | git am` download for maintainers.

### `builds.sr.ht`: Ephemeral VM-Based CI

Unlike container-based CI platforms that share a host kernel, `builds.sr.ht` executes every job inside a fresh, isolated **QEMU/KVM virtual machine**. This allows builds to run across diverse operating systems—Alpine Linux, Arch Linux, Debian, Fedora, NixOS, FreeBSD, and OpenBSD—and even test kernel modules or Docker/Podman builds cleanly inside the VM.

Build manifests live in `.build.yml` (or up to four files in `.builds/*.yml` per repository):

```yaml
# .builds/ci.yml
image: alpine/3.21
packages:
  - go
  - git
sources:
  - https://git.sr.ht/~alice/my-tool
environment:
  CGO_ENABLED: "0"
tasks:
  - test: |
      cd my-tool
      go test -race ./...
  - build: |
      cd my-tool
      go build -o bin/my-tool ./cmd/my-tool
triggers:
  - action: email
    condition: failure
    to: alice@example.com
```

> [!TIP]
> When a `builds.sr.ht` job fails, you can enable SSH access in the manifest (or via `hut builds ssh <job-id>`) to open an interactive shell directly inside the live VM and inspect the failing state before it tears down.

### `todo.sr.ht`: Email-Integrated Issue Tracking

`todo.sr.ht` provides lightweight bug and task tracking where every ticket has both a web URL and an email thread address. Users can open tickets, post comments, and close issues either from the web UI or by replying to notification emails.

### `man.sr.ht` and `pages.sr.ht`: Documentation and Static Sites

- **`man.sr.ht`**: Git-backed documentation wikis rendered from Markdown or Gemtext.
- **`pages.sr.ht`**: Static site hosting for project documentation and personal pages, deployed via `hut pages publish` from a local directory or a `builds.sr.ht` task.

## Composing the Suite with `hut`

The official `hut` CLI wraps the GraphQL APIs of all `sr.ht` services into a single terminal workflow:

```bash
# Authenticate once with a meta.sr.ht personal access token
hut init

# Create a repository, push, and submit a local build manifest without committing it
hut git create my-tool
git push git@git.sr.ht:~alice/my-tool main
hut builds submit .builds/ci.yml

# List open tickets on todo.sr.ht and inspect mailing list patchsets
hut todo list --tracker my-tool
hut lists patchset list --mailing-list ~alice/my-tool-dev
```

## Service Summary

| Subdomain | Purpose | Primary Interface |
| :--- | :--- | :--- |
| `meta.sr.ht` | Accounts, OAuth2, SSH/PGP keys | Web, GraphQL |
| `git.sr.ht` | Git repositories, diffs, webhooks | SSH, Smart HTTPS, GraphQL |
| `lists.sr.ht` | Mailing lists, `mbox` archives, patchsets | SMTP, Web, GraphQL |
| `builds.sr.ht` | Ephemeral multi-OS QEMU/KVM CI | `.build.yml`, SSH debug, GraphQL |
| `todo.sr.ht` | Issue trackers and triage | Email, Web, GraphQL |
| `man.sr.ht` | Git-backed wikis | Git, Web |
| `pages.sr.ht` | Static web hosting | `hut pages`, HTTPS |
