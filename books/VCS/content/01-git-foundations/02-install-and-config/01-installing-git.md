---
title: Installing Git
---
# Installing Git

Running an up-to-date Git release (2.45+ in 2025–2026) gives you modern defaults, security fixes, and current tooling such as `git switch`, `git restore`, `merge.conflictStyle = zdiff3`, SSH commit signing, `git replay`, and the `reftable` ref backend. Outdated OS-bundled builds—especially on enterprise Linux and unconfigured macOS—are a frequent source of missing flags and subtle incompatibilities.

## Platform Installation

### Linux

Most distributions package Git natively, though LTS releases may lag behind upstream:

```bash
# Ubuntu / Debian (use the Git Maintainers PPA for current releases on Ubuntu)
sudo add-apt-repository -y ppa:git-core/ppa
sudo apt update && sudo apt install -y git

# Fedora / RHEL 9+
sudo dnf install -y git

# Arch Linux
sudo pacman -S --needed git

# Nix / NixOS (declarative user or system profile)
nix profile install nixpkgs#git
```

### macOS

macOS ships a stub at `/usr/bin/git` that either prompts to install Apple's Xcode Command Line Tools or invokes Apple's older patched Git build. Install upstream Git via Homebrew and ensure Homebrew's `bin` directory precedes `/usr/bin` in `PATH`:

```bash
brew install git
```

Verify which binary your shell resolves:

```bash
which -a git
# Expected first line on Apple Silicon: /opt/homebrew/bin/git
git --version
```

### Windows and WSL2

For native Windows, install Git for Windows (which bundles OpenSSH, Git Credential Manager, and Git Bash) via `winget`:

```powershell
winget install --id Git.Git -e --source winget
```

If you develop inside **WSL2**, install Git inside your Linux distribution (`apt`, `pacman`, etc.) and keep repositories on the Linux filesystem (e.g., `~/workspace/`) rather than `/mnt/c/`. Accessing `/mnt/c/` crosses the 9P filesystem bridge, making `git status` and `git log` orders of magnitude slower on large repositories.

## Verifying the Installation

Check both the version and where Git finds its helper binaries:

```bash
git --version
git --exec-path
```

## Recommended Companion Tools

| Tool | Role | Install Example |
| :--- | :--- | :--- |
| **OpenSSH** | SSH transport and SSH commit signing (`ssh-keygen`, `ssh-agent`) | Pre-installed on Linux/macOS; `openssh` package |
| **Git LFS** | Large binary asset pointer tracking | `brew install git-lfs` / `apt install git-lfs` |
| **delta** | Syntax-highlighted, side-by-side diff pager | `brew install git-delta` / `pacman -S git-delta` |
| **gh / glab** | Forge CLI and scoped HTTPS credential helper | `brew install gh` / `pacman -S github-cli` |

> [!TIP]
> After installing `git-lfs`, run `git lfs install` once per user account so the global `filter.lfs` hooks are registered in your `~/.gitconfig`.

## Common Failure Modes

- **macOS `/usr/bin/git` shadowing Homebrew**: If `which git` still prints `/usr/bin/git` after `brew install git`, add `eval "$(/opt/homebrew/bin/brew shellenv)"` to `~/.zprofile` and restart your shell.
- **Old LTS Git missing modern features**: SSH commit signing requires Git 2.34+, `push.autoSetupRemote` requires 2.37+, and `reftable` requires 2.45+. If you see `error: unsupported gpg.format: ssh`, upgrade Git.
- **Windows MAX_PATH limit (260 characters)**: Deeply nested repositories fail to check out on Windows unless `git config --global core.longpaths true` is enabled.
