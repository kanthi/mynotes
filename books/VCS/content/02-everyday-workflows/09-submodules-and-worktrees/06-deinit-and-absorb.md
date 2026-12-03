---
title: deinit and absorbgitdirs
---
# deinit and absorbgitdirs

Managing submodule lifecycles over months of branch switches and repository upgrades requires two specialized maintenance commands: `git submodule deinit` to cleanly deactivate or remove a submodule, and `git submodule absorbgitdirs` to relocate legacy embedded `.git/` directories into the superproject's `.git/modules/` store.

## Deinitializing Submodules with `deinit`

`git submodule deinit` unregisters a submodule from `.git/config` and empties its working directory **without** removing the submodule from `.gitmodules` or deleting the `160000` gitlink from the superproject's tree.

```bash
# Deinitialize a single clean submodule
git submodule deinit deps/libcore

# Deinitialize all submodules in the repository
git submodule deinit --all
```

After running `deinit`, the directory `deps/libcore/` remains as an empty placeholder directory, `submodule.deps/libcore.active` and `.url` are removed from `.git/config`, and `git submodule status` prefixes the entry with `-` (uninitialized).

> [!NOTE]
> `git submodule deinit` preserves `.git/modules/deps/libcore/` inside the superproject's `.git` directory. If you later run `git submodule update --init deps/libcore`, Git restores the working tree from the local object cache without re-cloning from the remote.

### Handling Dirty Submodules (`-f` / `--force`)

If the submodule working tree has local modifications or untracked files, `git submodule deinit` refuses to delete them:

```text
error: Submodule 'deps/libcore' could not be deactivated as it contains local modifications
```

Once you have verified that no unpushed commits or needed edits remain, pass `-f` (`--force`):

```bash
git submodule deinit -f deps/libcore
```

### `deinit` vs. Completely Removing a Submodule

Deinitializing is temporary; permanently deleting a submodule from the project requires removing its registration, working tree, index entry, and cached module database:

```bash
# 1. Deinitialize the submodule and empty its working directory
git submodule deinit -f deps/libcore

# 2. Remove the gitlink from the index and the entry from .gitmodules
git rm -f deps/libcore

# 3. Remove the cached repository database (prevents stale state on re-add)
rm -rf .git/modules/deps/libcore

# 4. Commit the removal
git commit -m "build: remove libcore submodule"
```

## Migrating Embedded `.git` Directories with `absorbgitdirs`

Older versions of Git—and some third-party Git clients—stored each submodule's full repository database directly inside `<submodule>/.git/` rather than inside the superproject's `.git/modules/<name>/`.

An embedded `<submodule>/.git/` directory causes a severe failure mode when switching branches: if you switch from a branch that has `deps/libcore` to an older branch that does **not** have `deps/libcore`, Git refuses to delete `deps/libcore/` because doing so would destroy the `.git/` database inside it.

`git submodule absorbgitdirs` solves this by moving the embedded `.git/` directory into `.git/modules/<name>/` and replacing `<submodule>/.git` with a lightweight `gitdir:` pointer file:

```bash
git submodule absorbgitdirs
```

You can also target a specific submodule path:

```bash
git submodule absorbgitdirs deps/libcore
```

Before running `absorbgitdirs`:

```text
app/
├── .git/
└── deps/
    └── libcore/
        └── .git/          <-- full repository database (blocks branch switching)
```

After running `absorbgitdirs`:

```text
app/
├── .git/
│   └── modules/
│       └── deps/
│           └── libcore/   <-- relocated repository database
└── deps/
    └── libcore/
        └── .git           <-- file: "gitdir: ../../.git/modules/deps/libcore"
```

`absorbgitdirs` works recursively across nested submodules as well: if a submodule itself contains submodules with embedded `.git/` directories, `absorbgitdirs` relocates them into the immediate parent's `modules/` directory.

> [!TIP]
> Run `git submodule absorbgitdirs` immediately after upgrading legacy repositories or importing submodules created by tools that write standalone `.git/` folders. Once absorbed, `git switch` and `git checkout` can freely create and remove submodule directories across branches without risking history loss.

## Common Failure Modes

- **Deleting a submodule with `rm -rf deps/libcore` only**: Removing the directory manually leaves `submodule.deps/libcore.url` in `.git/config`, leaves `.git/modules/deps/libcore` on disk, and leaves the `160000` gitlink in the index, causing `git status` to report a deleted submodule. Always use `git submodule deinit` + `git rm`.
- **Re-adding a submodule at the same path without clearing `.git/modules/`**: If you `git rm` a submodule and later `git submodule add` a different repository at the same path without deleting `.git/modules/<name>`, Git may reuse the old cached object store or fail with a name conflict unless `--name` is specified.
- **Unpushed commits inside an absorbed submodule**: Even with `.git/modules/` safely stored in the superproject, `git submodule deinit -f` wipes the working tree and resets any uncommitted changes. Check `git -C deps/libcore log --branches --not --remotes` before deinitializing.
