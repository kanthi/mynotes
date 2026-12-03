---
title: Theory
---

# Theory: Default is Gravity; Lock-in is Extra Objects Outside Git

Git itself is a portable, decentralized protocol. Every clone carries the full commit DAG, every branch and tag can be mirrored with `git push --mirror`, and the entire history can be serialized into a single offline file with `git bundle`. Yet migrating an engineering organization from one code host to another is rarely a `git remote set-url` command. The friction comes from everything the platform stores *outside* Git.

## The Boundary Between Git and the Platform

A Git repository's portable state lives inside `.git/objects/` and `.git/refs/`. Everything else a modern hosting platform provides—pull request threads, inline code review comments, approval policies, issue trackers, CI/CD workflows, container registries, dependency alerts, and role-based access control—lives in the platform's proprietary database, outside Git's object model.

| Layer | Stored Inside Git? | Portability |
| :--- | :--- | :--- |
| Commits, trees, blobs, annotated tags | Yes | Lossless via `git clone --mirror` or `git bundle` |
| Branch and tag refs | Yes | Lossless via standard Git refs |
| `git notes` and commit trailers (`Signed-off-by`, `Co-authored-by`) | Yes | Portable across any Git server |
| Pull requests, review comments, approval state | No | Platform API export only; cannot be pushed via `git push` |
| CI/CD definitions (`.github/workflows/*.yml`, `.gitlab-ci.yml`) | File is in Git; runner execution & secrets are not | Syntax and runner environment are vendor-specific |
| Branch protection rules, CODEOWNERS enforcement, SSO/RBAC | No | Configured via platform UI/API/Terraform |

## Default as Gravity

When one platform captures the majority of public open-source repositories and developer accounts, it creates two-sided network gravity:

1. **Identity gravity:** Developers already hold accounts, SSH keys, GPG/SSH signing keys, and contribution histories on the default platform. Joining a new project requires zero onboarding.
2. **Ecosystem gravity:** Third-party tools—CI SaaS, security scanners, dependency bots, preview environments, and IDE integrations—target the default platform's API and webhook schema first.
3. **Workflow gravity:** Engineers internalize platform-specific conventions (fork-and-PR, `workflow_dispatch`, `CODEOWNERS`, status checks) as if they were properties of Git itself.

Gravity reduces coordination cost for teams that stay inside the default ecosystem. It becomes operational risk when an organization assumes Git portability equals *platform* portability.

## Quantifying Lock-In

Lock-in is not binary; it is proportional to the volume of engineering state and automation coupled to proprietary platform objects:

- **Low lock-in:** Git history, standard `Makefile`/containerized CI scripts invoked by a thin runner shim, and commit-message trailers (`Reviewed-by:`, `Fixes:`) rather than platform-only metadata.
- **High lock-in:** Business-critical deployment pipelines written exclusively in proprietary workflow expressions, years of architectural decisions buried in PR review comments with no commit/ADR trail, and permission models tied to platform-specific teams and OIDC token claims.

> [!IMPORTANT]
> If your CI/CD logic, architectural rationale, and release approvals cannot be understood from a bare `git clone` alone, your engineering memory lives in the hosting vendor's database rather than in version control.

## Designing for Reversible Hosting

Keeping hosting reversible does not require abandoning modern platform features; it requires keeping the *source of truth* inside Git wherever practical:

- Put build, test, and lint logic into repo-local scripts or containers (`just`, `make`, `nix`, or `Dockerfile`) so CI YAML is a thin trigger, not a programming language.
- Record architectural decisions and review rationale in commit messages or in-repo docs (`docs/adr/`) rather than leaving them exclusively in ephemeral PR threads.
- Mirror critical repositories (`git clone --mirror`) to secondary storage or an independent forge so a platform outage, account suspension, or billing dispute never blocks emergency releases.

For the concrete history of how one platform achieved this gravitational center, see [How GitHub Became Default](01-how-github-became-default.md). For a breakdown of the non-Git state layer across hosting architectures, see [Platform Architecture](../02-platform-architecture/00-theory.md).
