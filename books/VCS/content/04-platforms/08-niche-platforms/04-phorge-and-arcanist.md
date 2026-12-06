---
title: Phorge and Arcanist
---

# Phorge and Arcanist

**Phorge** is the active, community-maintained fork of Phabricator, paired with **Arcanist** (`arc`), its command-line review and workflow tool. Originally built at Facebook and later maintained by Phacility until Phacility discontinued active maintenance in 2021, Phabricator was forked by its community as Phorge to restore active security patching, PHP 8.x compatibility, and ongoing development.

Phorge represents a fundamentally different workflow from GitHub/GitLab pull requests: **pre-commit, revision-based code review** coupled tightly with repository hosting, task tracking, automated rule routing, and CI orchestration.

## Core Suite Architecture

Phorge is a cohesive suite of integrated applications written in PHP and backed by MySQL/MariaDB and background worker daemons (`phd`):

| Application | Role | Mainstream Equivalent |
| :--- | :--- | :--- |
| **Diffusion** | Git, Mercurial, and Subversion repository browser and hosting | GitHub / GitLab Repos |
| **Differential** | Pre-commit code review (Revisions `D123`) | Pull / Merge Requests |
| **Maniphest** | Issue, bug, and sprint task tracking (`T456`) | GitHub Issues / Jira |
| **Herald** | Event-driven rule engine (auto-add reviewers, block merges, trigger alerts) | CODEOWNERS + custom bots |
| **Harbormaster** | CI build plan orchestrator and status reporter | GitHub Actions / Jenkins bridge |
| **Conduit** | JSON-over-HTTP RPC API used by `arc` and external automation | REST / GraphQL APIs |

Underneath the web UI, `phd` (the Phabricator/Phorge Daemon) continuously polls or receives hooks for hosted/mirrored repositories, runs repository indexing, dispatches Harbormaster build plans, and processes Herald rules asynchronously.

## Pre-Commit Review vs. Branch-Based Pull Requests

In a pull-request model, developers push temporary feature branches (`feat/fix-auth`) to a shared remote, open a PR comparing two branches, and accumulate fixup commits until merge.

In Phorge's **Differential** model, remote repositories stay clean—often containing only `main` and release branches. Developers work locally, run `arc diff`, and upload a **Diff** attached to a Differential **Revision** (for example `D1042`).

```text
Developer Workstation                          Phorge Server
  git commit (local)
       |
       +--- arc diff -------------------------> Differential Revision D1042
       |                                          |-- runs .arclint / unit tests
       |                                          |-- triggers Herald + Harbormaster
       |                                          |<-- Reviewer accepts D1042
       |
       +--- arc land -------------------------> Diffusion (pushes squashed/rebased commit to main)
                                                  |-- auto-closes D1042
```

Key consequences of this workflow:

- **Stacked diffs without remote branch sprawl**: Developers can stack local commits (`D1042 -> D1043 -> D1044`) and update each revision independently with `arc diff` without managing dozens of remote branches.
- **Automated review governance via Herald**: Herald rules inspect changed paths, diff size, author group, or commit messages and automatically add blocking reviewers (`Blocking Reviewers`) before `arc land` is allowed.
- **Clean linear history**: `arc land` defaults to squashing or rebasing the approved local branch onto `main` and embedding `Differential Revision: https://phorge.example.com/D1042` in the final commit message, linking every commit in `git log` permanently to its review record.

## Hands-On: Configuring and Using Arcanist (`arc`)

### Repository Configuration (`.arcconfig` and `.arclint`)

Add `.arcconfig` to the repository root so `arc` knows which Phorge instance and default branch to target:

```json
{
  "phabricator.uri": "https://phorge.internal.example/",
  "repository.callsign": "CORE",
  "history.immutable": false,
  "arc.land.onto.default": "main"
}
```

Optionally define `.arclint` to enforce formatting and static analysis locally *before* a diff ever reaches reviewers:

```json
{
  "linters": {
    "gofmt": {
      "type": "script-and-regex",
      "script-and-regex.script": "gofmt -l",
      "script-and-regex.regex": "/^(?P<file>.*)$/",
      "include": "(\\.go$)"
    }
  }
}
```

### Daily `arc` Workflow

Authenticate once with Conduit (`arc install-certificate`), then create, review, and land changes from the terminal:

```bash
# 1. Work on a local branch and commit changes
git checkout -b fix/rate-limiter
git commit -am "limiter: enforce per-IP token bucket burst"

# 2. Run linters/tests and upload revision D1042 for review
arc diff main

# 3. After reviewer feedback, amend locally and update the existing revision
git commit --amend
arc diff main --update D1042

# 4. Pull and test someone else's revision locally
arc patch D1045

# 5. Once accepted and Harbormaster passes, land onto main
arc land
```

## Operations and Failure Modes

- **Running abandoned Phabricator instead of Phorge**: Legacy Phacility Phabricator repositories stopped receiving upstream fixes in 2021 and break on PHP 8.2+. New deployments and existing instances should run **Phorge** (`we.phorge.it`) for active PHP 8 support and security patches.
- **`phd` daemon stalls and stale repository locks**: If `phd` crashes or is killed mid-fetch, Diffusion repositories can remain stuck behind stale lockfiles, freezing Harbormaster builds and commit indexing. Monitor `phd status` and configure systemd supervision for `phd start`.
- **PHP and MySQL tuning pitfalls**: Phorge relies on specific MySQL `sql_mode`, `max_allowed_packet`, and `innodb_buffer_pool_size` settings to store large diffs and audit logs; misconfigured `max_allowed_packet` causes `arc diff` uploads on large refactors to fail with HTTP 500 errors.
- **Contributor onboarding friction**: Developers accustomed exclusively to GitHub's web "Edit & Open PR" button face a steep initial hurdle installing PHP CLI + `arc` and learning `arc diff` / `arc land`. Phorge works best in disciplined engineering organizations that standardize developer tooling across teams.

> [!NOTE]
> Teams that want Differential-style stacked commits on top of GitHub or GitLab without deploying Phorge often adopt standalone stacking tools (`ghstack`, `spr`, `graphite`, or `jj` + GitHub) rather than migrating their entire forge.
