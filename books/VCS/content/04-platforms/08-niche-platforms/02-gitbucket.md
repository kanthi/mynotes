---
title: GitBucket
---

# GitBucket

GitBucket is an open-source (Apache 2.0) Git hosting platform written in **Scala** on the Java Virtual Machine (JVM). Distributed as a single executable `.war` archive, it provides GitHub-compatible repository browsing, pull requests, issues, wikis, Git LFS, and a Scala/Java plugin SPI tailored to organizations already operating JVM infrastructure.

## Architecture and JVM Integration

Unlike Go-based forges (`Gitea`, `Forgejo`, `Gogs`) that shell out to the native `git` binary for repository operations, GitBucket embeds **JGit** directly inside the JVM process:

- **Web and Servlet Layer**: Built with Scala, Scalatra, and Jetty (embedded when launched with `java -jar`, or deployable into an existing Tomcat/Jetty servlet container).
- **Git Protocol Engine**: JGit handles `git-upload-pack`, `git-receive-pack`, commit graph traversal, diffs, and merges in-process over both Smart HTTP and an embedded Apache MINA SSHD server.
- **Database Layer**: Ships with an embedded H2 database for evaluation, and supports PostgreSQL and MySQL/MariaDB in production.
- **Plugin SPI**: Plugins are distributed as `.jar` files placed in `GITBUCKET_HOME/plugins/`, extending core hooks for pages hosting, gist snippets, CI status notifications, and custom authentication.

```text
Client (git / HTTPS / SSH)
   |
   +---> Reverse Proxy (Nginx / Caddy) ---> Jetty / Tomcat (gitbucket.war)
   |                                           |-- JGit (in-process Git)
   +---> Port 29418 (MINA SSHD) ---------------|-- Scalatra Web UI & API
                                               |-- Plugins (*.jar)
                                               |-- JDBC ---> PostgreSQL / MySQL
```

## Production Deployment and Configuration

Never run GitBucket with its default embedded H2 database in production. Configure an external PostgreSQL database and explicit JVM heap bounds.

### Launching with Systemd and External PostgreSQL

Create `GITBUCKET_HOME/database.conf` before starting the service:

```hocon
db {
  url = "jdbc:postgresql://127.0.0.1:5432/gitbucket"
  user = "gitbucket"
  password = "replace-with-strong-password"
}
```

Run GitBucket as a dedicated systemd service with controlled heap sizing and reverse-proxy awareness:

```ini
[Unit]
Description=GitBucket Git Platform
After=network.target postgresql.service

[Service]
User=gitbucket
Group=gitbucket
Environment="GITBUCKET_HOME=/var/lib/gitbucket"
ExecStart=/usr/bin/java -Xms1g -Xmx2g -XX:+UseG1GC -jar /opt/gitbucket/gitbucket.war --port=8080 --host=127.0.0.1
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Place Nginx or Caddy in front of port `8080` and pass `X-Forwarded-Proto` and `X-Forwarded-For` headers so GitBucket generates accurate HTTPS clone URLs and OAuth/LDAP redirects. Ensure `client_max_body_size` in Nginx is set high enough (or `0` for unlimited) so large `git push` packfiles and Git LFS uploads are not rejected with `413 Request Entity Too Large`.

### Backups

Because repository data and database state live separately, back up both consistently:

1. Dump PostgreSQL with `pg_dump -Fc gitbucket > gitbucket.dump`.
2. Snapshot `/var/lib/gitbucket/repositories` and `/var/lib/gitbucket/lfs` (ideally during a quiet window or via filesystem snapshots).

## Feature Set and Plugin Ecosystem

Out of the box, GitBucket covers core team workflows:

- **Collaboration**: Pull requests with inline diff comments, protected branches, issue trackers, milestones, labels, and repository wikis.
- **Enterprise Authentication**: Built-in LDAP/Active Directory binding and OIDC/OAuth support without requiring paid enterprise tiers.
- **Plugin Extensions**: Common additions include `gitbucket-gist-plugin`, `gitbucket-pages-plugin`, `gitbucket-ci-plugin`, and `gitbucket-notifications-plugin`, installed by dropping `.jar` releases into `/var/lib/gitbucket/plugins/` and restarting the JVM.

GitBucket does **not** include a built-in container/CI runner engine like GitLab CI or Forgejo Actions. It integrates cleanly with Jenkins, TeamCity, or external webhook consumers instead.

## Performance Characteristics and Failure Modes

- **H2 database corruption under concurrency**: Running the default embedded H2 file database under multi-user push/PR traffic leads to lock timeouts and corrupted database files on ungraceful shutdowns. Always migrate to PostgreSQL or MySQL before onboarding a team.
- **JGit heap exhaustion on large repositories**: Because JGit executes packfile generation, diffing, and blame inside the JVM heap, a repository with massive binary history or simultaneous shallow clones can trigger `OutOfMemoryError` if `-Xmx` is undersized. Size `-Xmx` conservatively (2–4 GB for active teams) and enforce Git LFS for binaries.
- **Plugin ABI breakage on upgrades**: GitBucket plugins compile against internal Scala/Java APIs that change across minor/major releases. Always verify plugin compatibility and test upgrades in staging before upgrading `gitbucket.war`, or the server may fail to boot with `NoSuchMethodError`.
- **Non-standard SSH port**: GitBucket's embedded MINA SSHD server defaults to port `29418` rather than `22` to avoid privileged-port binding as a non-root JVM user. Document the port in `~/.ssh/config` (`Host git.internal` with `Port 29418`) or forward port `22` at the load balancer.
