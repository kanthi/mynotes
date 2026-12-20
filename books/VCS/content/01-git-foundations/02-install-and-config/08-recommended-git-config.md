# Recommended Modern `~/.gitconfig` Baseline

Git ships with conservative defaults designed for backward compatibility with scripts written twenty years ago. Setting a small, intentional `~/.gitconfig` baseline eliminates daily friction—better diffs, clearer merge conflicts, automatic branch tracking, safer rebases, and automatic identity switching between personal and work repositories.

![Git configuration precedence layers with includeIf conditional profiles](../../../images/diagram-vcs-config-layers.svg)

## The 2026 baseline `~/.gitconfig`

Drop this into `~/.gitconfig` (replacing the placeholder name and email) and adjust to taste:

```ini
[init]
    defaultBranch = main

[core]
    autocrlf = input
    fsmonitor = true
    untrackedCache = true

[diff]
    algorithm = histogram
    colorMoved = plain
    mnemonicPrefix = true
    renames = true

[merge]
    conflictStyle = zdiff3

[pull]
    rebase = true

[push]
    default = simple
    autoSetupRemote = true
    followTags = true

[fetch]
    prune = true
    pruneTags = true
    all = true

[rebase]
    autoSquash = true
    autoStash = true
    updateRefs = true

[rerere]
    enabled = true
    autoupdate = true

[branch]
    sort = -committerdate

[tag]
    sort = version:refname

[commit]
    verbose = true

[column]
    ui = auto

[transfer]
    fsckObjects = true

[help]
    autocorrect = prompt
```

## Why each setting earns its place

| Setting | What changes | Why it helps |
| :--- | :--- | :--- |
| `diff.algorithm = histogram` | Smarter diff alignment than Myers | Produces cleaner hunks when code blocks move or repeat |
| `diff.colorMoved = plain` | Highlights moved lines in distinct colors | Lets reviewers spot pure refactors vs. real logic edits instantly |
| `diff.mnemonicPrefix = true` | Uses `i/` (index), `w/` (worktree), `c/` (commit) instead of `a/` / `b/` | Tells you at a glance what two trees you are comparing |
| `merge.conflictStyle = zdiff3` | Adds the common merge base (`\|\|\|\|\|\|\|`) and trims shared prefix/suffix | Reveals *both* sides' intent instead of guessing from 2-way markers |
| `push.autoSetupRemote = true` | Automatically sets upstream on first push | Ends the `git push --set-upstream origin <branch>` error loop |
| `fetch.prune = true` | Removes stale remote-tracking branches on fetch | Keeps `git branch -a` accurate after PRs are merged and deleted |
| `rebase.autoSquash = true` | Reorders `fixup!` / `squash!` commits automatically | Makes interactive rebase effortless on review branches |
| `rebase.updateRefs = true` | Moves stacked branch pointers automatically during rebase | Eliminates manually rebasing child branches in a stack |
| `rerere.enabled = true` | Records and replays conflict resolutions | Never resolve the same rebase conflict twice |
| `branch.sort = -committerdate` | Lists most recently touched branches first | Active work stays at the top instead of alphabetical noise |
| `commit.verbose = true` | Embeds the full diff below the scissor line in your editor | Prevents committing stray debug prints or wrong files |
| `transfer.fsckObjects = true` | Verifies object integrity on fetch/push/receive | Catches corrupted or tampered objects before they enter your repo |

> [!TIP]
> `core.fsmonitor = true` speeds up `git status` dramatically on large repositories. Verify your Git version supports the built-in daemon (`git fsmonitor--daemon status`), or disable it inside network filesystems (NFS/SMB) where file-watch events are unreliable.

## Conditional identities with `includeIf`

Instead of manually overriding `user.email` in every work repo, match on directory prefix in `~/.gitconfig`:

```ini
[includeIf "gitdir:~/work/"]
    path = ~/.gitconfig-work

[includeIf "gitdir:~/oss/"]
    path = ~/.gitconfig-oss
```

Inside `~/.gitconfig-work`:

```ini
[user]
    name = Alice Developer
    email = alice@company.example
    signingkey = ~/.ssh/id_ed25519_work.pub

[gpg]
    format = ssh

[commit]
    gpgsign = true
```

Note the trailing slash on `gitdir:~/work/`: Git treats it as a recursive glob covering every repository nested underneath `~/work/`.

## Verifying which layer won

When a setting behaves unexpectedly, ask Git which exact file supplied the winning value:

```bash
git config --show-origin --get merge.conflictStyle
git config --show-origin --list
```

Output shows the exact config file path (or `command line:`) next to every active key.

## Related chapters

- [Config layers](02-config-layers.md) — system, global, local, and worktree scopes
- [Identity](03-identity.md) — author vs. committer identity
- [Reading `diff3` and `zdiff3` conflict markers](../../02-everyday-workflows/03-branching-and-merging/15-zdiff3-conflict-markers.md) — deep dive on 3-way conflict resolution
- [Diff algorithms: Myers, Patience, and Histogram](../../02-everyday-workflows/01-commits-and-history/10-diff-algorithms-myers-patience-histogram.md) — why histogram outperforms Myers
