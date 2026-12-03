---
title: SSH vs HTTPS
---
# SSH vs HTTPS

Git supports two primary network transports for `clone`, `fetch`, and `push`: **SSH** and **HTTPS**. Both encrypt traffic in transit and offer equivalent push/pull performance over Git protocol v2; the practical difference lies in port availability, credential lifecycle, and multi-account ergonomics.

## Transport Comparison

| Dimension | SSH (`git@host:org/repo.git`) | HTTPS (`https://host/org/repo.git`) |
| :--- | :--- | :--- |
| **Port** | TCP 22 (or 443 via `ssh.github.com`) | TCP 443 (works through almost all firewalls and HTTP proxies) |
| **Authentication** | Ed25519 or FIDO2 (`ed25519-sk`) keypair | Fine-grained PAT, OAuth token, GCM, or OIDC workload token |
| **Credential Expiry** | Keys do not expire unless revoked by org policy | Short-lived OAuth tokens or expiring fine-grained PATs |
| **Multi-Account** | Explicit host aliases in `~/.ssh/config` | Scoped per-path via `credential.useHttpPath = true` |
| **CI/CD Pipelines** | Deploy keys (read/write per repo) | Ephemeral OIDC / installation tokens (preferred in 2025–2026) |

> [!TIP]
> For interactive developer workstations, **SSH with Ed25519 (or hardware-backed `ed25519-sk`)** or **HTTPS via `gh auth setup-git` / Git Credential Manager** are both production-grade. In CI/CD, prefer ephemeral HTTPS tokens issued per job over long-lived static SSH keys.

## Configuring SSH Transport

Generate an Ed25519 key (or hardware-backed FIDO2 key with `ed25519-sk` if you use a YubiKey):

```bash
ssh-keygen -t ed25519 -C "ada@example.org" -f ~/.ssh/id_ed25519_personal
```

Configure `~/.ssh/config` so SSH uses the exact key intended for each host and never exhausts `MaxAuthTries` by offering unrelated keys from `ssh-agent`:

```text
# ~/.ssh/config
Host github.com
    HostName github.com
    User git
    IdentityFile ~/.ssh/id_ed25519_personal
    IdentitiesOnly yes
    AddKeysToAgent yes

Host github-work
    HostName github.com
    User git
    IdentityFile ~/.ssh/id_ed25519_work
    IdentitiesOnly yes
    AddKeysToAgent yes
```

Test authentication without cloning a repository:

```bash
ssh -T git@github.com
ssh -T git@github-work
```

With the `github-work` alias, clone work repositories using `git clone git@github-work:acme-corp/service.git`. Alternatively, keep standard remote URLs and override the SSH command per directory using `includeIf` and `core.sshCommand`:

```ini
# ~/.config/git/work.inc
[core]
    sshCommand = ssh -i ~/.ssh/id_ed25519_work -o IdentitiesOnly=yes
```

### Bypassing Port 22 Blocks

If a corporate firewall or hotel network blocks outbound TCP port 22, route GitHub SSH traffic over port 443 in `~/.ssh/config`:

```text
Host github.com
    HostName ssh.github.com
    Port 443
    User git
    IdentityFile ~/.ssh/id_ed25519_personal
    IdentitiesOnly yes
```

## Configuring HTTPS Transport

Never store plaintext tokens in `~/.git-credentials` (`credential.helper = store`). Use an OS-backed credential helper that stores tokens encrypted in your keychain or fetches short-lived OAuth tokens:

```bash
# Option A: GitHub CLI as credential helper (Linux, macOS, Windows)
gh auth login
gh auth setup-git

# Option B: Git Credential Manager (cross-platform, supports GitHub, GitLab, Azure DevOps, Bitbucket)
git config --global credential.helper manager
```

If you use multiple accounts on the same HTTPS host (e.g., `https://github.com/personal-org` and `https://github.com/acme-corp`), enable path-scoped credentials so Git passes the repository path to the helper:

```bash
git config --global credential.useHttpPath true
```

## Transparent URL Rewriting (`insteadOf`)

Build tools such as Go (`go get`), Cargo, and npm often fetch private dependencies using HTTPS URLs even when your machine is configured for SSH. Rewrite URL prefixes transparently in `~/.gitconfig`:

```ini
[url "git@github.com:acme-corp/"]
    insteadOf = https://github.com/acme-corp/
```

Scope `insteadOf` to your private organization prefix (`acme-corp/`) rather than all of `https://github.com/` so public open-source clones and CI containers without SSH keys continue to work over unauthenticated HTTPS.

## Common Failure Modes

- **`Permission denied (publickey)` when multiple keys exist**: `ssh-agent` offers every loaded key in sequence, and GitHub/GitLab drops the connection after a few failed attempts before reaching the right key. Always set `IdentitiesOnly yes` in `~/.ssh/config`.
- **Blanket `insteadOf = https://github.com/` breaking builds**: Rewriting all `https://github.com/` URLs breaks Docker builds, submodules, or scripts running in environments without an SSH key. Restrict `insteadOf` to private org paths.
- **Stale cached PAT in credential helper**: After rotating or revoking a token, `git push` keeps failing with `403` until you erase the cached entry with `git credential reject` or `gh auth refresh`.
- **Confusing remote URL format**: `https://git@github.com/...` is invalid; SSH uses `git@github.com:org/repo.git` (SCP-like syntax) or `ssh://git@github.com/org/repo.git`.
