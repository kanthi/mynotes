---
title: Hook Templates and CI
---

# Hook Templates: Sharing Hooks Across Repos

Git deliberately does not copy `.git/hooks/` during `git clone`. Automatically executing arbitrary scripts downloaded from an untrusted remote would turn `git clone` into a remote code execution vector. Because local hooks are never cloned, teams need explicit mechanisms to distribute shared hooks—and server-side or CI enforcement to guarantee policy compliance.

## Local Sharing Mechanisms

Before Git 2.54 introduced native [config-based hooks](08-config-based-hooks.md), teams relied on three patterns to share hooks across developer machines and repositories.

| Mechanism | Scope | Update behavior | Primary trade-off |
|-----------|-------|-----------------|-------------------|
| `init.templateDir` | New clones and `git init` | Copies files once at clone time | Existing clones never receive updates automatically |
| `core.hooksPath` | Global or per-repo config | Reads directly from a tracked directory | Shadows `.git/hooks/`, breaking `git-lfs` unless chained |
| Hook managers (`pre-commit`, `lefthook`, `husky`) | Per-repo manifest (`.pre-commit-config.yaml`, `lefthook.yml`) | Pulls pinned tool versions on install/update | Adds a runtime dependency (Python, Go, or Node) |
| Config-based hooks (Git 2.54+) | `hook.<name>` in any Git config + `include.path` | Runs multiple named hooks plus `.git/hooks/` | Ignored silently on Git older than 2.54 |

### Using `core.hooksPath` in a Tracked Repository

Storing hooks in a versioned `.githooks/` directory inside the repository and pointing `core.hooksPath` to it keeps hook updates in sync with `git pull`:

```bash
# Inside the repository
mkdir -p .githooks
cat <<'EOF' > .githooks/pre-commit
#!/usr/bin/env bash
set -euo pipefail
git diff --cached --check
EOF
chmod 0755 .githooks/pre-commit

# Each developer opts in once per clone
git config --local core.hooksPath .githooks
```

> [!WARNING]
> Setting `core.hooksPath` replaces `.git/hooks/` entirely. If the repository uses `git-lfs` or another tool that installs its own script in `.git/hooks/pre-push` or `.git/hooks/post-checkout`, `core.hooksPath` silently disables those hooks unless your `.githooks/` scripts explicitly invoke them.

### Using `init.templateDir` for Personal Defaults

If you want personal hooks (such as a global `commit-msg` format check or secret scanner) copied into every new repository you initialize or clone, set `init.templateDir`:

```bash
mkdir -p ~/.config/git/templates/hooks
install -m 0755 ~/bin/my-commit-msg ~/.config/git/templates/hooks/commit-msg
git config --global init.templateDir ~/.config/git/templates
```

Running `git init` inside an existing repository re-applies the template directory without overwriting existing hooks, though it will not update hooks you already modified.

## Local Hooks vs. CI and Server Enforcement

Local hooks are **courtesy checks**: they run in milliseconds on the developer's machine to catch formatting errors, trailing whitespace, or accidental secrets before a commit or push leaves the laptop. However, local hooks have fundamental gaps:

1. Any developer can bypass client-side commit and push hooks with `--no-verify`.
2. Commits created through a forge's web UI (GitHub, GitLab, Gitea) never touch a local clone.
3. Developer laptops may have different linter versions or skip installing the repo's hook config altogether.

Server-side hooks (`pre-receive`, `update`) and CI pipelines (GitHub Actions, GitLab CI) are **policy enforcement**. They run on infrastructure the developer cannot bypass.

```text
  Developer Machine (Fast, Bypassable)         Server / CI (Authoritative, Unbypassable)
  ─────────────────────────────────────         ────────────────────────────────────────
  pre-commit  ──► syntax, whitespace, secrets   pre-receive ──► branch rules, size caps
  commit-msg  ──► conventional subject check    CI pipeline ──► full test suite, SAST,
  pre-push    ──► fast unit tests, LFS budget                   exact same linters pinned
```

### Sharing One Check Script Between Hooks and CI

Avoid duplicating validation logic in both `.githooks/pre-commit` and `.github/workflows/ci.yml`. Put the check logic in a repository script (for example `scripts/check-format.sh`) and call it from both places, passing `--staged` locally and `--all` or a commit range in CI:

```yaml
# .github/workflows/ci.yml
name: Validate
on: [pull_request, push]
jobs:
  checks:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - name: Run repository policy checks
        run: ./scripts/check-commit-range.sh "${{ github.event.pull_request.base.sha || github.event.before }}" HEAD
```

## Failure Modes

- **Silent opt-in drift**: A team commits `.githooks/` to the repository, assumes everyone ran `git config --local core.hooksPath .githooks`, and discovers months later that new hires never enabled it. Fix this by running the same checks in CI on every pull request.
- **Tool version skew**: A developer runs `ruff` 0.9 locally while CI pins `ruff` 0.11, causing CI to reject commits that passed `pre-commit`. Pin tool versions in a lockfile, Nix flake, devcontainer, or `pre-commit` manifest.
- **Slow local hooks**: Putting a 3-minute integration test suite into `pre-commit` trains developers to pass `--no-verify` on every commit. Keep `pre-commit` under a second and move slower checks to `pre-push` or CI.
