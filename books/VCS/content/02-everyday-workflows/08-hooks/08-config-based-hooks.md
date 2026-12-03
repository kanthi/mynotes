---
title: 'Config-based hooks: sharing hooks without copying files into .git/hooks'
---

# Config-based hooks: sharing hooks without copying files into `.git/hooks`

Traditional `.git/hooks/` allows only one executable file per event (`pre-commit`, `pre-push`), and setting `core.hooksPath` replaces `.git/hooks/` completely. Git 2.54+ solves both limitations with **config-based hooks**: named `[hook "<name>"]` sections declared in Git configuration files that compose cleanly across system, global, local, and included repository configs without overwriting `.git/hooks/`.

![Where Git 2.54+ finds the hooks for one event: config sources in parse order, the run list, and the switches](../../../images/diagram-vcs-config-based-hooks.svg)

## Defining Named Hooks in Git Config

Each configured hook lives in a `[hook "<friendly-name>"]` section with at least two keys: `event` (which hook lifecycle event triggers it) and `command` (the executable or shell command line to run).

```ini
[hook "lint"]
  event = pre-commit
  command = ./scripts/lint-staged.sh

[hook "secrets"]
  event = pre-commit
  command = gitleaks protect --staged --no-banner

[hook "format"]
  event = pre-commit
  command = ./scripts/check-format.sh
```

A single `[hook "<name>"]` block can also subscribe to multiple events by repeating `event = ...`, while `command` uses last-one-wins semantics:

```ini
[hook "policy-check"]
  event = pre-commit
  event = pre-push
  command = ./scripts/policy-check.sh
```

## Config Parse Order and Execution Order

Git collects hooks for an event by reading configuration sources in standard parse order:

1. **System** (`/etc/gitconfig`)
2. **Global** (`~/.gitconfig` or `$XDG_CONFIG_HOME/git/config`)
3. **Local** (`.git/config`)
4. **Included files** (`include.path` or `includeIf.*` referenced from any of the above)

For a given event (such as `pre-commit`), Git builds the run list in the order it encounters `hook.<name>.event` entries during config parsing, and **always runs the traditional `.git/hooks/<event>` script last**. Every hook in the list runs unless one exits non-zero, which aborts the Git operation.

Inspect the exact resolved order in any repository with `git hook list`:

```bash
git hook list --show-scope pre-commit
```

```text
local	lint
local	secrets
local	format
```

## Sharing Hooks via `include.path` Without Copying Files

Because Git never executes config files tracked inside a cloned repository automatically, teams commit a shared hook config file (for example `.githooks.gitconfig`) to the repository and opt in once per clone using `include.path`:

```ini
# .githooks.gitconfig (committed to the repository)
[hook "lint"]
  event = pre-commit
  command = ./scripts/lint-staged.sh

[hook "conventional-msg"]
  event = commit-msg
  command = ./scripts/check-commit-msg.sh
```

Each developer enables the shared hooks with a single local config command:

```bash
git config --local include.path ../.githooks.gitconfig
```

> [!NOTE]
> `include.path` inside `.git/config` resolves relative to `.git/`, which is why the path is `../.githooks.gitconfig` to reach the repository root. Unlike `core.hooksPath`, this leaves `.git/hooks/` intact so tools like `git-lfs` continue to run last without manual chaining.

## Switches, Disabling, and Parallelism

Config-based hooks provide fine-grained controls without editing scripts:

| Setting | Effect |
|---------|--------|
| `hook.<name>.enabled = false` | Disables one named hook (for example, `git -c hook.lint.enabled=false commit`) |
| `hook.<event>.enabled = false` | Disables all config-based hooks for `<event>` (in Git 2.56.0, a traditional `.git/hooks/<event>` script still runs) |
| `git commit --no-verify` | Skips `pre-commit` and `commit-msg` hooks entirely (both config-based and `.git/hooks/`) |
| `hook.<event>.jobs = <N>` | Allows up to `<N>` parallel hook jobs when hooks opt in with `hook.<name>.parallel = true` |

> [!IMPORTANT]
> Commit-time hooks (`pre-commit`, `prepare-commit-msg`, `commit-msg`) remain serial even when `hook.<event>.jobs > 1` is configured, preventing concurrent index or message-file races. Parallelism applies to hooks that explicitly set `parallel = true` on non-serializable events.

## Backward Compatibility and Failure Modes

- **Git older than 2.54**: Older Git clients silently ignore `[hook "..."]` configuration keys and run only `.git/hooks/` or `core.hooksPath`. Enforce critical checks in CI or server-side hooks so teammates on older Git versions do not silently skip validation.
- **Wrong `include.path` base directory**: Writing `include.path = .githooks.gitconfig` instead of `../.githooks.gitconfig` makes Git look for `.git/.githooks.gitconfig` and silently find nothing. Verify with `git hook list pre-commit`.
- **Command-line quoting in `command = ...`**: Git passes `command` to the shell; quote paths or wrap complex logic in a tracked script under `scripts/` so behavior stays identical across Bash, Dash, and CI runners.
