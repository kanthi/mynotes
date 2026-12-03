---
title: Git Alone vs Git Hosting
---

# Git Alone vs Git Hosting

A bare Git repository hosted over SSH with `git-shell` is a fully functional remote VCS server. Understanding where raw Git stops and a hosting platform begins clarifies what operational complexity you actually pay for when deploying a forge.

## What Raw Git Provides Out of the Box

A standard Linux server with OpenSSH and `git` installed already includes the core transport and hook primitives:

- **Transport binaries**: `git-upload-pack` serves clones and fetches; `git-receive-pack` accepts pushes.
- **Restricted shell (`git-shell`)**: Replaces `/bin/bash` for the `git` system user so SSH clients can only execute Git pack commands and cannot open interactive shells.
- **Server-side hooks**: `pre-receive`, `update`, and `post-receive` scripts inside `hooks/` can inspect incoming refs and objects, reject policy violations, or trigger external scripts.
- **Read-only web views**: Lightweight CGI/FastCGI tools like `cgit` or `gitweb` render commit logs and diffs directly from bare repositories without a database.

### Provisioning a Bare Repository with Policy Enforcement

You can enforce branch protection on a raw SSH Git server using a `pre-receive` hook inside a bare repository:

```bash
#!/usr/bin/env bash
set -euo pipefail

# Example: Initialize a bare repo with a pre-receive hook protecting main
REPO_DIR="/srv/git/core-service.git"
git init --bare "$REPO_DIR"

cat <<'EOF' > "$REPO_DIR/hooks/pre-receive"
#!/usr/bin/env bash
set -euo pipefail

ZERO_SHA="0000000000000000000000000000000000000000"

while read -r old_sha new_sha ref_name; do
  if [[ "$ref_name" == "refs/heads/main" ]]; then
    # Block branch deletion
    if [[ "$new_sha" == "$ZERO_SHA" ]]; then
      echo "ERROR: Deleting refs/heads/main is prohibited." >&2
      exit 1
    fi
    # Block non-fast-forward (force) pushes
    if [[ "$old_sha" != "$ZERO_SHA" ]]; then
      base=$(git merge-base "$old_sha" "$new_sha" || true)
      if [[ "$base" != "$old_sha" ]]; then
        echo "ERROR: Force-push to refs/heads/main is prohibited." >&2
        exit 1
      fi
    fi
  fi
done
EOF

chmod +x "$REPO_DIR/hooks/pre-receive"
```

## Capability Comparison: Raw Git vs. Hosting Platform

| Capability | Raw Git (`git-shell` + SSH) | Gitolite / Minimal Wrapper | Full Hosting Platform (Forge) |
| :--- | :--- | :--- | :--- |
| **Clone / Fetch / Push** | Native | Native | Native (SSH + Smart HTTP) |
| **Per-branch & path ACLs** | Custom `update` hook | Built-in config repo | Web UI / API rulesets + `CODEOWNERS` |
| **SSH key lifecycle** | Manual `~/.ssh/authorized_keys` | Git-managed keydir | Self-service UI + SAML/OIDC + expiration |
| **Code review & approvals** | None (email patches only) | None | PRs/MRs, inline diffs, approval gates |
| **CI/CD orchestration** | Custom `post-receive` script | Custom `post-receive` | Native runners, matrix builds, status checks |
| **Forking & cross-repo PRs** | Manual `git remote` | Limited | First-class object deduplication / alternates |
| **Audit logging & compliance** | `sshd` logs only | `gitolite` logs | Immutable clone/push/admin audit stream |

## Where Raw Git Breaks Down at Team Scale

Raw Git over SSH scales remarkably well for small, high-trust groups, but fails predictably as organizations grow:

1. **No self-service onboarding or key rotation**: Every new developer or CI bot requires an administrator to edit `authorized_keys` and map Unix group permissions.
2. **No pre-merge state machine**: A `pre-receive` hook can reject unformatted code synchronously, but it cannot hold a proposed change in a staging ref while a 20-minute integration suite runs and two reviewers debate a line-level diff.
3. **Storage duplication across forks**: Without forge-managed Git alternates (`objects/info/alternates`) or shared object pools, 50 developer forks of a 2 GB repository consume 100 GB of disk instead of 2 GB plus deltas.
4. **No HTTP token auth or granular scopes**: `git-shell` relies on SSH keys that grant full read/write access to everything the Unix user can touch, making short-lived, read-only CI deploy tokens difficult to implement cleanly.

## Failure Modes of DIY Bare-Git Servers

- **NFS lock corruption**: Placing bare `.git` directories on shared NFS mounts to scale across multiple SSH frontends leads to stale `*.lock` files and corrupted packed-refs during concurrent pushes.
- **Unbounded `git-upload-pack` memory spikes**: Without rate limiting and shallow-clone policies, a handful of misconfigured CI jobs running full `git clone` in a tight loop can exhaust server RAM and CPU compressing packfiles.
- **Hook drift across repositories**: Copying `pre-receive` scripts manually into individual `.git/hooks/` directories inevitably leaves newly created repositories unprotected unless centralized via `core.hooksPath`.

> [!TIP]
> Use raw Git over SSH for personal backups, embedded appliances, or single-team mirrors where zero runtime dependencies matter most. Move to a forge the moment you need self-service access control, asynchronous CI status gating, or auditable code review.
