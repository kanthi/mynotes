---
title: Identity, Email, and Essential Settings
---
# Identity, Email, and Essential Settings

A reliable Git setup establishes an explicit commit identity, enables cryptographic commit signing, and replaces legacy 2005-era defaults with modern 2025–2026 settings for branching, merging, diffing, and syncing.

## Commit Identity

Set your name and email, and enable `user.useConfigOnly` so Git never guesses an address from your local hostname:

```bash
git config --global user.name "Ada Lovelace"
git config --global user.email "ada@example.org"
git config --global user.useConfigOnly true
```

Verify what Git will stamp onto your next commit without creating one:

```bash
git var GIT_AUTHOR_IDENT
git var GIT_COMMITTER_IDENT
```

If you work across multiple organizations, combine `user.useConfigOnly = true` (with no global `user.email`) and `includeIf` blocks as shown in [Config Layers](02-config-layers.md). Any repository outside your configured directories will refuse to commit until you explicitly set `user.email` locally.

## Cryptographic Signing with SSH Keys

Since Git 2.34, SSH keys are the standard mechanism for signing commits and tags—eliminating GPG keyring management, pinentry prompts, and key-server expiration headaches while reusing the Ed25519 key you already use for transport.

```bash
# Configure SSH signing globally
git config --global gpg.format ssh
git config --global user.signingkey ~/.ssh/id_ed25519.pub
git config --global commit.gpgsign true
git config --global tag.gpgsign true

# Configure local signature verification
mkdir -p ~/.config/git
echo "ada@example.org $(cat ~/.ssh/id_ed25519.pub)" >> ~/.config/git/allowed_signers
git config --global gpg.ssh.allowedSignersFile ~/.config/git/allowed_signers
```

If your private key is managed by 1Password, a YubiKey (`ed25519-sk`), or `ssh-agent`, pointing `user.signingkey` to the `.pub` file (or literal public key string) lets Git delegate the signing operation directly to `ssh-keygen -Y sign` via your agent.

Verify signatures locally on any commit:

```bash
git log -1 --show-signature
```

> [!NOTE]
> On GitHub and GitLab, uploading an SSH key for **Authentication** does not automatically authorize it for **Signing**. You must add the public key separately as a **Signing Key** in your account settings for commits to display the `Verified` badge.

## Essential Modern Defaults (2025–2026)

Apply this baseline configuration for predictable merges, cleaner diffs, and safer remote synchronization:

```ini
# ~/.gitconfig
[init]
    defaultBranch = main

[pull]
    rebase = true

[rebase]
    autoStash = true
    autoSquash = true

[fetch]
    prune = true
    pruneTags = true

[push]
    default = simple
    autoSetupRemote = true

[branch]
    sort = -committerdate

[tag]
    sort = version:refname

[diff]
    algorithm = histogram
    colorMoved = default
    renames = copies

[merge]
    conflictStyle = zdiff3

[rerere]
    enabled = true

[help]
    autocorrect = prompt
```

### Why These Settings Matter

- **`merge.conflictStyle = zdiff3`** (Git 2.35+): Displays the common ancestor (`|||||||`) between ours and theirs, and trims lines that match on both sides—making three-way conflict resolution dramatically clearer than the default two-way markers.
- **`diff.algorithm = histogram`**: Produces cleaner, more readable diffs around moved or repeated blocks (such as closing braces or YAML keys) than the default `myers` algorithm.
- **`push.autoSetupRemote = true`** (Git 2.37+): Automatically sets upstream tracking on `git push` for a new local branch without requiring `-u origin <branch>` every time.
- **`fetch.prune = true`**: Removes stale `refs/remotes/origin/*` pointers automatically when branches are deleted on the remote.
- **`pull.rebase = true` + `rebase.autoStash = true`**: Keeps local feature history linear on `git pull` instead of creating accidental merge commits, while safely stashing and reapplying uncommitted edits.
- **`rerere.enabled = true`**: Records how you resolved a merge or rebase conflict so identical conflicts in subsequent rebases resolve automatically.

### Line Endings (`core.autocrlf`)

| Platform | Recommended Setting | Reason |
| :--- | :--- | :--- |
| **Linux / macOS** | `core.autocrlf = input` | Converts accidental CRLF to LF on commit; never alters files on checkout |
| **Windows (native)** | `core.autocrlf = true` (or `false` + `.gitattributes`) | Checks out CRLF for Windows tools while storing LF in Git objects |

For cross-platform teams, enforce line endings per file type in a committed `.gitattributes` file (`* text=auto eol=lf`) rather than relying on every developer's `core.autocrlf`.

## Common Failure Modes

- **Missing `allowedSignersFile`**: Running `git log --show-signature` or `git verify-commit HEAD` prints `error: gpg.ssh.allowedSignersFile needs to be configured` even though signing succeeded. Populate `~/.config/git/allowed_signers` with `<email> <public-key>` entries for yourself and teammates.
- **Broken `pull.rebase = true` on dirty trees**: Without `rebase.autoStash = true`, `git pull` aborts whenever you have unstaged changes in tracked files.
- **Unintended `core.autocrlf = true` on Linux**: Setting `true` on Linux injects `\r\n` into checked-out shell scripts and breaks shebang lines (`#!/usr/bin/env bash\r`). Always use `input` on Unix systems.
