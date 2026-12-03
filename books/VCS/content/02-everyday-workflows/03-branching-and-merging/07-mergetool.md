---
title: mergetool
---

# mergetool

While small conflicts are fastest to resolve in a text editor with `zdiff3` markers, multi-hunk conflicts across large files benefit from a dedicated three-way merge tool. `git mergetool` extracts the three index stages (`BASE`, `LOCAL`, `REMOTE`) into temporary files, launches your configured visual or terminal diff/merge editor, and stages the resulting `MERGED` file once the tool exits cleanly.

## How `git mergetool` Works Under the Hood

For each unmerged path in the index (`git ls-files -u`), `git mergetool` performs four steps:

1. Exports stage `1` to `<file>_BASE_<pid>`, stage `2` to `<file>_LOCAL_<pid>`, and stage `3` to `<file>_REMOTE_<pid>`.
2. Invokes the configured tool with `$BASE`, `$LOCAL`, `$REMOTE`, and `$MERGED` (the working-tree path).
3. Saves a backup of the pre-resolution conflicted file as `<file>.orig` (unless disabled).
4. Checks the tool's exit code (or modification timestamp if `trustExitCode` is false) and runs `git add <file>` on success.

## Configuring Modern Merge Tools

Git ships built-in support for common terminal and GUI tools. Pick one that fits your environment:

| Tool | `merge.tool` value | Environment | Strengths |
| :--- | :--- | :--- | :--- |
| Neovim (`nvim -d`) | `nvimdiff` | Terminal / SSH | Four-window layout (`LOCAL`, `BASE`, `REMOTE`, `MERGED`) |
| VS Code | `vscode` | GUI / Remote | Inline 3-way merge editor with checkboxes |
| Meld | `meld` | Linux / macOS GUI | Side-by-side 3-pane visual diff with click-to-apply arrows |
| KDiff3 | `kdiff3` | Cross-platform GUI | Strong auto-merge and 3-way character-level highlighting |
| Beyond Compare | `bc` | Cross-platform GUI | Fast on huge files, directory + 3-way merge |

### Example: Neovim (`nvimdiff`)

```bash
git config --global merge.tool nvimdiff
git config --global mergetool.prompt false
git config --global mergetool.keepBackup false
```

Inside `nvimdiff`, the top row shows `LOCAL` (ours), `BASE` (common ancestor), and `REMOTE` (theirs), while the bottom window shows `MERGED` (the output file). Use `:diffget LO`, `:diffget BA`, or `:diffget RE` from the bottom window to pull a hunk, then `:wqa` to save and exit.

### Example: VS Code

```bash
git config --global merge.tool vscode
git config --global mergetool.vscode.cmd 'code --wait --merge $REMOTE $LOCAL $BASE $MERGED'
git config --global mergetool.prompt false
git config --global mergetool.keepBackup false
```

Passing `--wait` is mandatory: without it, `code` returns immediately to the shell, causing `git mergetool` to assume you finished resolving before you even edited the file.

### Example: Meld

```bash
git config --global merge.tool meld
git config --global mergetool.meld.useAutoMerge true
git config --global mergetool.prompt false
git config --global mergetool.keepBackup false
```

## Essential `mergetool` Safety Settings

- **`mergetool.keepBackup = false`**: Prevents leftover `*.orig` files from cluttering your working tree and accidentally getting committed with `git add .`. (If you keep backups enabled, add `*.orig` to your global `.gitignore`.)
- **`mergetool.prompt = false`**: Skips the interactive `Hit return to start merge resolution tool` prompt before every conflicted file.
- **`mergetool.writeToTemp = true`**: Writes `BASE`, `LOCAL`, and `REMOTE` temporary files in `$TMPDIR` rather than the repository directory, keeping file watchers and build tools from triggering on temporary files.

## Running and Recovering

Invoke `git mergetool` during a conflicted merge, rebase, or cherry-pick:

```bash
# Resolve all conflicted files sequentially
git mergetool

# Or target a single file
git mergetool src/router.go
```

If you close the merge tool without resolving or want to discard a bad edit and re-run on that file:

```bash
git checkout --conflict=zdiff3 src/router.go
git mergetool src/router.go
```

`git checkout --conflict=zdiff3 <file>` regenerates the original conflict state from the index stages (`1`, `2`, `3`), allowing a clean retry.

## Failure Modes

- **GUI tool detaches immediately (`trustExitCode` trap)**: Launching a GUI editor without `--wait` (or equivalent blocking flag) exits with status `0` immediately, causing `git mergetool` to stage unresolved conflict markers. Always test your `mergetool` command on a scratch conflict and verify `git diff --check` afterward.
- **Committing `.orig` backups**: Leaving `mergetool.keepBackup` at its default (`true`) leaves `<file>.orig` untracked in the working tree. Set `keepBackup = false` globally.
- **Using `mergetool` on binary files**: Visual text merge tools cannot merge binary files. Resolve binary conflicts directly with `git checkout --ours <file>` or `git checkout --theirs <file>`.
