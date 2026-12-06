---
title: The Forgejo Fork
---

# The Forgejo Fork

In October 2022, a governance dispute split the Gitea ecosystem. A newly formed for-profit company, Gitea Ltd., assumed control of the Gitea trademarks and domain without prior consensus from the broader contributor community. In response, contributors—backed by the German non-profit **Codeberg e.V.**—forked Gitea in December 2022 to establish **Forgejo** under democratic, non-profit stewardship.

## From Soft Fork to Independent Codebase

Forgejo's technical trajectory unfolded in two distinct phases:

1. **Soft Fork Phase (2022–2024)**: Forgejo maintained database and configuration compatibility with Gitea while rebasing security patches, accessibility fixes, and community features atop upstream releases. During this window, administrators could swap a Gitea binary for a Forgejo binary in place.
2. **Hard Fork Phase (2024–2026, Forgejo 7.0+)**: In early 2024, Forgejo formally transitioned to an independent codebase, dropping upstream rebases. Subsequent major releases (Forgejo 8, 9, 10, 11, and beyond) diverged across database schemas, internal APIs, runner protocols, and licensing.

> [!IMPORTANT]
> Cross-migrating between modern Gitea (1.22+) and modern Forgejo (9.0+) is no longer a drop-in binary swap. Schema migrations, `app.ini` sections, and Actions runner versions have diverged; moving between them requires an explicit migration path or repository export/import.

## Technical and Licensing Divergence

By 2025–2026, the two projects differ in concrete engineering areas beyond governance:

| Dimension | Gitea | Forgejo |
| :--- | :--- | :--- |
| **Governance** | Gitea Ltd. (commercial entity) | Codeberg e.V. (non-profit, community steering) |
| **License** | MIT (core) + commercial Enterprise tiers | MIT (inherited) + GPLv3-or-later for new Forgejo code (v9+) |
| **Federation** | Minimal / experimental | Active ForgeFed / ActivityPub federation development |
| **CI/CD Runner** | `act_runner` | `forgejo-runner` (diverged protocol & container isolation features) |
| **Security Defaults** | Permissive migration/webhook defaults | Stricter SSRF blocking, `ALLOWED_HOST_LIST`, hardened CSP |
| **Enterprise Features** | Commercial add-ons (SSO/SCIM, audit) | All features open source; no proprietary enterprise tier |

### Security Hardening in Forgejo

Forgejo treats multi-tenant public hosting (such as Codeberg) as a primary design target. That drives stricter default boundaries around Server-Side Request Forgery (SSRF) during repository mirroring and webhook delivery:

```ini
[webhook]
; Prevent webhooks from probing cloud metadata endpoints or RFC1918 subnets
ALLOWED_HOST_LIST = external

[migrations]
; Block migrations from loopback and private network ranges
ALLOW_LOCALNETWORKS = false
```

### Federation and `forgejo-runner`

Forgejo invests heavily in **ForgeFed** (built on ActivityPub) to enable cross-instance issue tracking, stars, and pull requests without centralizing accounts on one server. Simultaneously, `forgejo-runner` evolved separately from Gitea's `act_runner`, adding tighter container resource controls, rootless execution improvements, and Forgejo-specific expression/context handling.

## Failure Modes During Migration or Upgrades

1. **Schema Divergence Trap**: Attempting to point a Forgejo 10+ binary at a Gitea 1.23+ database (or vice versa) fails during startup migrations or corrupts foreign-key expectations in `action_run` and `user` tables.
2. **Runner Mismatch**: Pairing `act_runner` with a newer Forgejo server (or `forgejo-runner` with Gitea) causes silent job-polling failures or `404`/`400` gRPC registration errors as the runner API contracts diverge.
3. **Strict SSRF Blocking Internal Webhooks**: Upgrading or migrating an internal enterprise instance to Forgejo with default `ALLOWED_HOST_LIST = external` silently breaks webhooks targeting internal Jenkins, Argo CD, or Mattermost hosts on `10.0.0.0/8` or `192.168.0.0/16`.

## Preflight Verification Before Upgrading or Switching

Before any major upgrade—or before migrating an older Gitea instance onto Forgejo's supported upgrade path—capture a consistent snapshot of database, configuration, and repository state:

```bash
# 1. Dump PostgreSQL state before touching binaries
pg_dump --format=custom --file=/var/backups/forge_pre_upgrade.dump forgejo

# 2. Archive app.ini, custom templates, and LFS/attachment data
tar -czf /var/backups/forge_data_pre_upgrade.tar.gz \
  /etc/forgejo/app.ini \
  /var/lib/forgejo/custom \
  /var/lib/forgejo/data/lfs

# 3. Inspect current schema version and installed binary version
forgejo --version
psql -U forgejo -d forgejo -c "SELECT version FROM version;"
```

If internal services rely on webhooks, explicitly whitelist their CIDR ranges or hostnames in `[webhook] ALLOWED_HOST_LIST` before restarting the service.
