---
title: 'Hands-On: SourceHut'
---

# Hands-On: SourceHut

Working effectively on SourceHut (`sr.ht`) revolves around three tools: the `hut` CLI for managing resources over GraphQL, `git send-email` (paired with `b4` for maintainers) for patch-based code review on `lists.sr.ht`, and `.build.yml` manifests for VM-isolated CI on `builds.sr.ht`.

## Installing and Authenticating the `hut` CLI

`hut` is the official Go CLI for SourceHut's GraphQL APIs (`meta`, `git`, `lists`, `todo`, `builds`, `pages`). Install it from your distribution package manager or Go toolchain, then generate a Personal Access Token (OAuth2 bearer token) in `meta.sr.ht` under **Account -> Personal access tokens**.

```bash
# Install via Go (or use pacman/apk/apt/nix depending on your OS)
go install git.sr.ht/~xenrox/hut@latest

# Interactive initialization: prompts for instance URL and OAuth2 token
hut init
```

`hut init` writes configuration to `~/.config/hut/config.yml` with `0600` permissions. Verify authentication and inspect your SSH keys registered on `meta.sr.ht`:

```bash
hut meta user show
hut meta ssh-key list
```

> [!WARNING]
> Treat the token in `~/.config/hut/config.yml` as root-equivalent for your SourceHut account. Never commit it or pass it into `.build.yml` in plaintext; use `builds.sr.ht` encrypted secrets instead.

## Creating and Pushing a Repository

Create a public or unlisted repository on `git.sr.ht`, add it as a Git remote, and push your default branch:

```bash
# Create repository and set visibility
hut git create --visibility public --description "Minimal HTTP health probe" healthprobe

# Initialize locally and push
mkdir healthprobe && cd healthprobe
git init -b main
cat <<'EOF' > README.md
# healthprobe

Minimal HTTP probe written in Go.
EOF
git add README.md
git commit -m "Initial commit"

git remote add origin git@git.sr.ht:~youruser/healthprobe
git push -u origin main
```

Inspect repository metadata or update its description without leaving the terminal:

```bash
hut git show healthprobe
hut git update --visibility public --default-branch main healthprobe
```

## Patch-Based Code Review with `lists.sr.ht`

On SourceHut, contributors email patches to a project's mailing list (for example `~youruser/healthprobe@lists.sr.ht`), and maintainers review and apply them locally.

### Configuring `git send-email`

Configure your local repository so `git send-email` targets the right list and tags subjects cleanly:

```bash
git config sendemail.to "~youruser/healthprobe@lists.sr.ht"
git config format.subjectPrefix "PATCH healthprobe"
```

Global SMTP settings live in `~/.gitconfig` (or `~/.config/git/config`). If your mail provider uses app passwords or `msmtp`, point `sendemail.smtpserver` accordingly:

```ini
[sendemail]
    smtpserver = /usr/bin/msmtp
    confirm = auto
    annotate = yes
```

### Submitting a Patch Series

Work on a local topic branch, commit clean logical changes, and send the diff against `main`:

```bash
git checkout -b feat/timeout-flag
# ... edit files and commit ...
git commit -s -m "cmd: add configurable request timeout flag"

# Preview the generated patch before sending
git format-patch --cover-letter -o /tmp/patches main..HEAD

# Send directly to the configured mailing list
git send-email --annotate main..HEAD
```

For a revised series after reviewer feedback, increment the version flag (`-v2`):

```bash
git rebase -i main
git send-email -v2 --annotate main..HEAD
```

> [!TIP]
> If you cannot configure local SMTP on a restricted network, `hut git send-email` submits patches directly over HTTPS using SourceHut's API, avoiding port 587/465 blocks.

### Reviewing and Applying Patches with `b4`

Maintainers do not need to save raw `.mbox` files manually from a web browser. Use `b4` (the kernel-grade patch-management CLI) to fetch, verify, and apply a thread from `lists.sr.ht` by its Message-ID:

```bash
# Download the latest revision of a patch series from lists.sr.ht
b4 am -o /tmp/review "<message-id@example.org>"

# Apply with 3-way merge fallback
git am -3 /tmp/review/*.mbx

# Verify build/tests, then push
git push origin main
```

## Declarative VM CI with `builds.sr.ht`

`builds.sr.ht` runs `.build.yml` manifests inside fresh QEMU virtual machines. Every build starts from a clean base OS image with full root access via `sudo` inside the guest.

### Writing a `.build.yml` Manifest

Create `.build.yml` at the repository root:

```yaml
image: alpine/latest
packages:
  - go
  - git
sources:
  - https://git.sr.ht/~youruser/healthprobe
environment:
  CGO_ENABLED: "0"
tasks:
  - build: |
      cd healthprobe
      go build -v ./...
  - test: |
      cd healthprobe
      go test -race -v ./...
triggers:
  - action: email
    condition: failure
    to: youruser@example.com
```

Push `.build.yml` to `main`. By default, `git.sr.ht` automatically triggers builds on push when `.build.yml` exists in the repository root. You can also submit a local manifest manually before committing:

```bash
hut builds submit .build.yml
hut builds list
```

### Managing Secrets and Interactive SSH Debugging

Never hardcode deployment keys or API tokens in `.build.yml`. Upload secrets to `meta.sr.ht` / `builds.sr.ht` and reference them by UUID:

```yaml
image: debian/bookworm
secrets:
  - 9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d
sources:
  - https://git.sr.ht/~youruser/healthprobe
tasks:
  - publish: |
      # Secret files are placed in ~/.ssh or ~/ depending on type
      ls -la ~/.ssh
```

When a build fails and logs are insufficient, attach an interactive SSH session directly to the failing VM using `hut`:

```bash
# List recent jobs and grab the job ID
hut builds list

# Open an interactive shell inside the live build VM
hut builds ssh <job-id>
```

> [!CAUTION]
> Interactive SSH debug sessions keep the VM running only for a bounded timeout after failure. Any edits made inside the VM are ephemeral and discarded as soon as the session ends.

## Tracking Issues with `todo.sr.ht`

Create and manage issue trackers from `hut` without opening a browser:

```bash
# Create a tracker
hut todo tracker create --visibility public --description "healthprobe issues" healthprobe

# File a ticket
hut todo ticket submit --tracker healthprobe --title "Handle TLS handshake timeout separately"

# List open tickets
hut todo ticket list --tracker healthprobe
```

## Operational Failure Modes

- **Mangled patches from webmail or Exchange**: Sending patches through corporate mailers that wrap lines at 72 characters or convert `text/plain` to `multipart/alternative` breaks `git am`. Always use `git send-email`, `msmtp`, or `hut git send-email`.
- **Silent CI trigger skips**: If `.build.yml` contains more than 4 `tasks:` or references an unsupported `image:` tag, `builds.sr.ht` rejects the manifest at submission time. Validate with `hut builds submit` on a branch before pushing.
- **Missing `sources:` entry**: Unlike GitHub Actions (`actions/checkout`), `builds.sr.ht` does not automatically clone your repository unless you list its URL in `sources:` (or `git.sr.ht` injects it for push-triggered builds). Missing `cd <repo>` in `tasks:` causes every command to run in `$HOME` against an empty directory.
- **Unauthenticated `sources:` for private repos**: Private repositories in `sources:` require an SSH deploy key stored as a `builds.sr.ht` secret UUID and added to the `secrets:` array; otherwise `git clone` fails at build startup.
