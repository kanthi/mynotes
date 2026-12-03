---
title: Updating Git on Linux
---

# Updating Git on Linux

Running a current Git release on Linux is both a security requirement and a workflow advantage. Recent Git versions (2.45+ through 2.50+) include patches for path-traversal and submodule/hook vulnerabilities, support modern commands (`git switch`, `git restore`, `git range-diff`, `git maintenance`), improve monorepo performance (`sparse-checkout` cone mode, `commit-graph`, `scalar`), and introduce the `reftable` reference backend for repositories with large numbers of refs.

## Inspecting the Current Installation

Before upgrading, check which `git` binary is active, its version, and where its helper binaries live:

```bash
git --version
which -a git
git --exec-path
```

```text
git version 2.47.1
/usr/bin/git
/usr/lib/git-core
```

If `which -a git` prints multiple paths (for example `/usr/local/bin/git` and `/usr/bin/git`), the first entry in `$PATH` wins. Check `$PATH` order before assuming an upgrade failed.

## Distribution Package Managers

Use your distribution's package manager first so security updates arrive automatically.

### Debian and Ubuntu

Default repositories on Ubuntu LTS and Debian Stable often ship older Git versions. On Ubuntu, add the official `git-core` PPA to track current upstream releases:

```bash
sudo apt update
sudo apt install -y software-properties-common
sudo add-apt-repository -y ppa:git-core/ppa
sudo apt update
sudo apt install -y git
```

On Debian Stable, check `bookworm-backports` (or the current release's `-backports` suite) before building from source:

```bash
sudo apt update
sudo apt install -t "$(lsb_release -cs)-backports" git
```

### Fedora, RHEL, Rocky, and AlmaLinux

Fedora ships recent Git releases directly:

```bash
sudo dnf upgrade --refresh git
```

Enterprise Linux derivatives (RHEL 8/9, Rocky, Alma) pin older Git versions for ABI stability. If your team needs features unavailable in the base repo (such as `reftable` or newer `git replay` flags), use an official module stream if available or build from source into `/usr/local`.

### Arch Linux

Arch tracks upstream Git closely:

```bash
sudo pacman -Syu git
```

> [!WARNING]
> On Arch Linux, never run `sudo pacman -Sy git` (partial upgrade). Always upgrade the full system with `-Syu` so shared libraries like `curl` and `openssl` stay ABI-compatible with the new `git` binary.

### User-Space Package Managers (Homebrew and Nix)

When you lack root privileges or want an isolated toolchain across distributions, Homebrew on Linux or Nix provides up-to-date Git without touching `/usr/bin/git`:

```bash
# Homebrew on Linux
brew upgrade git

# Nix profile
nix profile install nixpkgs#git
```

## Building Git from Source

Compile from source when an LTS server lacks a backport or when you need a specific release immediately after a CVE disclosure.

### 1. Install Build Dependencies

On Debian/Ubuntu:

```bash
sudo apt update
sudo apt install -y make gcc libssl-dev libcurl4-gnutls-dev \
  libexpat1-dev gettext zlib1g-dev libpcre2-dev asciidoc xmlto docbook2x
```

On Fedora/RHEL:

```bash
sudo dnf install -y make gcc openssl-devel curl-devel \
  expat-devel gettext-devel zlib-devel pcre2-devel asciidoc xmlto
```

> [!IMPORTANT]
> Do not omit `libcurl4-gnutls-dev` (or `curl-devel`). Without `libcurl` headers at compile time, Git builds without `git-remote-https`, and every `https://` clone or fetch fails with `fatal: unable to find remote helper for 'https'`.

### 2. Download, Verify, and Compile

Download a release tarball from `https://mirrors.edge.kernel.org/pub/software/scm/git/`, verify its GPG signature or SHA-256 checksum, and install into `/usr/local`:

```bash
GIT_VERSION=2.48.1
curl -fLO "https://mirrors.edge.kernel.org/pub/software/scm/git/git-${GIT_VERSION}.tar.xz"
tar -xf "git-${GIT_VERSION}.tar.xz"
cd "git-${GIT_VERSION}"

make prefix=/usr/local USE_LIBPCRE=YesPlease -j"$(nproc)" all doc
sudo make prefix=/usr/local install install-doc
```

Clear your shell's command lookup cache so the current session picks up `/usr/local/bin/git`:

```bash
hash -r
git --version
```

## Post-Upgrade Verification

After upgrading, verify HTTPS transport, credential helpers, and manpages:

```bash
git --version
git ls-remote https://github.com/git/git.git HEAD
man git-switch | head -n 5
```

If you use a system credential helper such as `libsecret` or Git Credential Manager, confirm it is still on `$PATH` and configured correctly:

```bash
git config --get-all credential.helper
```

For existing repositories that handle thousands of branches or tags, you can also check whether `git maintenance` is registered to keep `commit-graph` and packfiles optimized:

```bash
git maintenance start
```

## Common Failure Modes

- **`PATH` shadowing keeps the old binary active:** You installed Git into `/usr/local/bin/git`, but `/usr/bin` precedes `/usr/local/bin` in `$PATH`, or your shell cached `/usr/bin/git`. Run `which -a git` and `hash -r` (Bash/Zsh) to confirm the active binary.
- **`fatal: unable to find remote helper for 'https'`:** Git was compiled from source without `libcurl` development headers. Install `libcurl4-gnutls-dev` / `curl-devel`, run `make clean`, and rebuild.
- **Missing `git-switch` or `git-restore` manpages:** Building with `make all` compiles binaries only. Include `doc` and `install-doc` (or install the `git-man` / `git-doc` distro package) to update manual pages.
- **Permission errors after `sudo` or container upgrades (`dubious ownership`):** Newer Git versions enforce `safe.directory` checks when the repository directory owner differs from the current user UID. Fix directory ownership with `chown` rather than disabling security checks globally.
