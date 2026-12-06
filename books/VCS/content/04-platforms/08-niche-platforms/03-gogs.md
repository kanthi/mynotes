---
title: Gogs
---

# Gogs

Gogs ("Go Git Service") is a self-hosted Git web platform written in Go, designed for minimal resource consumption and zero-dependency deployment. First released in 2014, Gogs proved that a full GitHub-style web forge could run comfortably on a Raspberry Pi or a 512 MB VPS. Today, its architecture remains intentionally minimal, while most active community feature development has shifted to its forks **Gitea** and **Forgejo** (see [Origins and Philosophy](../04-gitea-and-forgejo/01-origins-and-philosophy.md)).

## Architecture and Resource Footprint

Gogs compiles to a single native binary containing the web server, template assets, and an optional built-in SSH server:

- **Runtime**: Go HTTP server using the Macaron web framework and XORM database layer.
- **Storage**: Bare Git repositories on local disk, invoked via the system `git` binary.
- **Databases**: Supports SQLite3, PostgreSQL, and MySQL/MariaDB.
- **Footprint**: Idles at roughly 40–100 MB RSS memory, making it viable on constrained ARM single-board computers, air-gapped lab appliances, and micro-VMs.

Unlike GitBucket (JVM) or GitLab (Rails + Gitaly + Sidekiq), Gogs requires no external background worker queue or search daemon.

## Minimalist Deployment and `app.ini`

Running Gogs in production requires the `git` binary, a dedicated system user (`git`), and a configuration file (`custom/conf/app.ini`):

```ini
APP_NAME = Lab Git Service
RUN_USER = git
RUN_MODE = prod

[server]
PROTOCOL         = http
HTTP_ADDR        = 127.0.0.1
HTTP_PORT        = 3000
DOMAIN           = git.lab.internal
ROOT_URL         = https://git.lab.internal/
DISABLE_SSH      = false
SSH_PORT         = 2222
START_SSH_SERVER = true

[database]
TYPE = postgres
HOST = 127.0.0.1:5432
NAME = gogs
USER = gogs
PASSWD = replace-with-strong-password

[security]
INSTALL_LOCK = true
SECRET_KEY   = replace-with-random-string
```

Setting `START_SSH_SERVER = true` on `SSH_PORT = 2222` lets Gogs serve Git over SSH without modifying the host's `/etc/ssh/sshd_config` or running as root. Place Nginx or Caddy in front of `127.0.0.1:3000` for TLS termination.

## Gogs vs. Gitea and Forgejo in 2025–2026

Gitea forked from Gogs in 2016 over single-maintainer governance bottlenecks, and Forgejo later forked from Gitea in 2022. Understanding the gap between Gogs and its descendants is essential before choosing Gogs for a new deployment:

| Capability | Gogs | Gitea / Forgejo |
| :--- | :--- | :--- |
| **Governance** | Single-owner repository | Multi-maintainer / Non-profit (Forgejo) |
| **Built-in CI/CD** | None (webhooks only) | Integrated Actions runners |
| **Package Registries** | None | OCI, npm, Cargo, Go, PyPI, Maven, etc. |
| **Authentication** | Local, LDAP, PAM, SMTP | Local, LDAP, OIDC, SAML, WebAuthn/2FA |
| **API & CLI Ecosystem** | Basic v1 REST API | Rich REST API, `tea` / `fj` CLIs, Terraform |
| **Memory Footprint** | ~50–100 MB RSS | ~150–300 MB RSS |

Gogs remains viable when you need a **read-only or small-team internal Git mirror** with basic issues and pull requests and explicitly want zero CI, zero package registries, and minimal moving parts. For general-purpose team collaboration, Forgejo or Gitea delivers substantially stronger security patching, 2FA/OIDC support, and ecosystem compatibility at a modest RAM cost.

## Failure Modes and Migration Reality

- **Slower security response on public instances**: Exposing a single-maintainer forge to the public internet increases exposure to unpatched Go or Git-parsing vulnerabilities. Restrict Gogs to private networks/VPNs or monitor release advisories closely.
- **SSH port conflicts**: Enabling `START_SSH_SERVER = true` on port `22` fails if OpenSSH (`sshd`) already binds port `22`, and running Gogs as root to bind privileged ports violates least privilege. Use port `2222` (or `DISABLE_SSH = true` with OpenSSH `authorized_keys` managed by Gogs).
- **SQLite locking under concurrent pushes**: While SQLite works for solo use, concurrent webhook deliveries and CI polling trigger `database is locked` errors. Use PostgreSQL for any multi-user instance.
- **Broken in-place database upgrades to Gitea/Forgejo**: Although Gitea originated from Gogs in 2016, database schemas and migration histories diverged years ago. Attempting to point a modern Forgejo or Gitea binary directly at a modern Gogs database will fail.

> [!CAUTION]
> To move off Gogs onto Forgejo or Gitea, never share or upgrade the database in place. Use Forgejo's built-in **New Migration -> Gogs** API importer or `git clone --mirror` to migrate repositories, issues, and pull requests cleanly into a fresh database.
