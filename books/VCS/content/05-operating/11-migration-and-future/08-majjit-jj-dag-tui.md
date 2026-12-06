---
title: 'Majjit: a Magit-style TUI for the Jujutsu DAG'
---

# Majjit: a Magit-style TUI for the Jujutsu DAG

Majjit brings the keyboard-driven, transient-menu ergonomics of Emacs's Magit to Jujutsu (`jj`) in a standalone terminal user interface (TUI). Instead of typing repetitive `jj log`, `jj describe`, `jj squash`, and `jj rebase -s ... -d ...` commands with manual Change IDs, you navigate the live commit DAG with cursor keys, inspect inline diffs and conflicts, and apply graph mutations directly to the node under your cursor.

## Why a DAG-Centric TUI Fits Jujutsu

Classic Git TUIs (like `lazygit` or Magit) center on staging hunks from the working tree into an index (`git add -p`), then committing. Because `jj` has no staging index and treats `@` as a live commit in a mutable DAG, the primary operations are **graph manipulations**:

- Splitting or squashing changes between `@` and ancestor commits.
- Moving subtrees (`rebase -s` vs. `rebase -r`) onto updated `trunk()` heads.
- Advancing bookmarks and resolving first-class conflicts across stacked commits.

Majjit maps these operations to single-keystroke commands and transient popups anchored to the currently highlighted Change ID, eliminating copy-pasting of 8-character Change IDs (`kntqzsqt`) from terminal scrollback.

## Core Layout and Visual DAG Navigation

When launched inside a `jj` workspace (`majjit`), the interface centers on the live revset graph:

- **DAG Graph Pane**: Renders `jj log` topology with `@` (the active working-copy commit), immutable `trunk()` commits, Change IDs, Commit IDs, bookmark labels, and `(conflict)` / `(empty)` indicators.
- **Diff / Details Pane**: Displays the commit message, changed file list, and unified diff (or conflict markers) for the highlighted node without leaving the TUI.

Typical navigation and inspection flow:

```text
j / k (or Up / Down)   Move selection across commits in the DAG
Enter / Tab            Expand or inspect full diff for the selected commit
d                      Open describe popup (edit commit message of selected node)
n                      Create a new commit on top of the selected node (jj new)
e                      Check out the selected node as @ (jj edit)
```

## Interactive Graph Mutations and Transient Workflows

Majjit mirrors Magit's two-step **action + flags** pattern so complex `jj` flags remain discoverable without memorizing CLI syntax:

### Squashing and Splitting Changes

To fold edits from `@` into a parent or arbitrary target commit in the stack:

1. Highlight the source commit (typically `@`) and press the **squash** key (`s`) to fold into its parent, or select a target commit in the DAG.
2. For hunk-level or file-level control, open the diff view, select specific files or hunks, and move only those changes into the target commit—leaving unrelated edits in `@`.

### Rebasing Subtrees vs. Single Commits

In `jj`, rebasing has three distinct modes that Majjit exposes as explicit choices in its rebase popup (`r`):

- **`-r` (revision)**: Moves *only* the selected commit onto the target destination, reparenting its children onto its old parent.
- **`-s` (source / subtree)**: Moves the selected commit *and all its descendants* onto the target destination (the standard way to restack a feature branch).
- **`-b` (branch)**: Moves the entire branch relative to the destination.

### Bookmark Management and Remote Sync

Pressing the bookmark (`b`) or fetch/push (`f` / `P`) keys lets you:

- Create or advance a bookmark to the highlighted Change ID (`jj bookmark set <name> -r <change-id>`).
- Run `jj git fetch` and immediately watch `trunk()` and remote bookmarks shift in the DAG pane.
- Run `jj git push --bookmark <name>` after verifying that no `(conflict)` badges remain on the stack.

### Operation Log Recovery

Pressing the operation-log view key (`o` or `l`) opens `jj op log` inside the TUI, allowing you to preview past transactions and trigger `jj undo` or `jj op restore <op-id>` if a rebase or `abandon` (`x`) produced an unexpected graph shape.

## Configuration and Terminal Setup

Because Majjit delegates repository mutations to `jj`, tuning your `~/.config/jj/config.toml` directly improves TUI responsiveness and diff readability:

```toml
[user]
name = "Ada Lovelace"
email = "ada@example.org"

[revsets]
# Keep the default DAG view focused on active work and recent trunk context
log = "present(@) | ancestors(immutable_heads().., 2) | present(trunk())"

[ui]
# Use a structural or side-by-side pager when viewing diffs outside the TUI
diff-formatter = ":git"
```

> [!TIP]
> Always configure a bounded `revsets.log` in large repositories. Rendering `all()` in a repository with 50,000+ historical commits stalls both `jj log` and any TUI wrapping it.

## Failure Modes

- **Slow TUI startup on large repositories**: If `jj log` evaluates an unbounded revset or scans untracked build directories (`node_modules/`, `target/`), Majjit will lag on every keystroke. Ensure build directories are in `.gitignore` and restrict `revsets.log` in `~/.config/jj/config.toml` to active heads and recent `trunk()` ancestors.
- **Keybinding collisions with terminal multiplexers**: Multiplexers like `tmux`, `zellij`, or Neovim's built-in `:terminal` intercept keys such as `Ctrl-b`, `Esc`, or `Alt-*` before they reach the TUI. Configure passthrough mode or dedicated prefix keys when running Majjit inside a nested terminal pane.
- **Accidental `abandon` on the wrong DAG node**: Pressing `abandon` while the cursor is on a parent commit rather than `@` drops that commit and rebases its children, which can look alarming if unintended. Do not panic or manually reconstruct edits—open the operation log (`jj op log`) and run `jj undo` immediately.
- **External `git` mutations desynchronizing the view**: Running `git checkout` or `git commit` in another terminal inside a colocated repo changes `.git/` state without notifying the TUI until `jj` snapshots. Trigger a manual refresh (or run `jj status`) so `jj` imports the external Git refs cleanly.
