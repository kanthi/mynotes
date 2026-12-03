---
title: Initializing a Repository
---

# Initializing a Repository

Initializing a repository creates the `.git` metadata directory that turns an ordinary folder into a Git-tracked project. You can initialize a brand-new empty directory or an existing folder that already contains source files.

## Creating a New Repository

Use `git init` with `-b main` (or configure `init.defaultBranch` globally) so the initial branch name matches modern hosting defaults:

```bash
mkdir my-service
cd my-service
git init -b main
```

```text
Initialized empty Git repository in /home/user/my-service/.git/
```

To create the directory and initialize it in a single command:

```bash
git init -b main my-service
```

Set `init.defaultBranch` once in your global config so future `git init` calls default to `main` automatically:

```bash
git config --global init.defaultBranch main
```

> [!NOTE]
> Running `git init` inside an existing repository is safe and non-destructive: Git prints `Reinitialized existing Git repository` and leaves existing objects, refs, and history intact while applying any newly specified templates or hooks.

## Inside the `.git` Directory

Inspecting `.git` right after `git init` shows the minimal structure Git needs to track history:

```bash
ls -la .git
```

```text
total 32
drwxr-xr-x 7 user user 4096 Dec  3 20:15 .
drwxr-xr-x 3 user user 4096 Dec  3 20:15 ..
-rw-r--r-- 1 user user   21 Dec  3 20:15 HEAD
-rw-r--r-- 1 user user   92 Dec  3 20:15 config
-rw-r--r-- 1 user user   73 Dec  3 20:15 description
drwxr-xr-x 2 user user 4096 Dec  3 20:15 hooks
drwxr-xr-x 2 user user 4096 Dec  3 20:15 info
drwxr-xr-x 4 user user 4096 Dec  3 20:15 objects
drwxr-xr-x 4 user user 4096 Dec  3 20:15 refs
```

| Path | Purpose |
| :--- | :--- |
| `HEAD` | Symbolic reference to the active branch (`ref: refs/heads/main`) |
| `config` | Repository-local configuration (overrides user and system config) |
| `hooks/` | Sample client-side hook scripts (`.sample` suffix disables them) |
| `info/exclude` | Local-only ignore rules that are not committed like `.gitignore` |
| `objects/` | Content-addressed object database (blobs, trees, commits, tags) |
| `refs/` | Branch pointers (`refs/heads/`) and tag pointers (`refs/tags/`) |

Notice that `refs/heads/main` does not exist yet, even though `.git/HEAD` contains `ref: refs/heads/main`. A new repository starts on an **unborn branch**—there is no commit for `main` to point to until you create the first commit.

```bash
cat .git/HEAD
git status
```

```text
ref: refs/heads/main
On branch main

No commits yet

nothing to commit (create/copy files and use "git add" to track them)
```

## Modern Initialization Options

Git 2.45+ supports options tailored for specific server, security, and scale requirements:

| Command | When to Use |
| :--- | :--- |
| `git init --bare repo.git` | Central remote or mirror repository with no working tree |
| `git init --ref-format=reftable` | Repositories with tens of thousands of branches/tags (Git 2.45+); stores refs in a compact binary table instead of loose files |
| `git init --object-format=sha256` | Environments requiring SHA-256 object hashes (ensure remotes and CI tooling support SHA-256 before adopting) |
| `git init --separate-git-dir=/path/to/git` | Keeps `.git` metadata outside the working directory (useful for synced folders or clean build contexts) |

> [!WARNING]
> Once a repository is created with `--object-format=sha256`, it cannot push to or fetch from a standard SHA-1 remote without explicit interoperability configuration. Stick to the default SHA-1 unless your entire toolchain is SHA-256 ready.

## Initializing an Existing Project

If you already have code on disk, run `git init -b main` inside the project root. Initializing does **not** stage or commit any existing files; it only creates `.git/`. Before running `git add .`, create a `.gitignore` file so build outputs, virtual environments, and secrets are never staged.

## Common Failure Modes

- **Initializing `$HOME` or `/` by mistake:** Running `git init` in your home directory makes every non-ignored folder under `~` appear as untracked files in `git status`. Check which repository Git thinks you are inside with `git rev-parse --show-toplevel`. If it points to `$HOME` unintentionally, remove `~/.git` after verifying it holds no real history.
- **Nested `.git` directories:** Running `git init` inside a subdirectory of an existing repository creates a nested repository. The outer repository treats that subdirectory as a **gitlink** (submodule-like entry) rather than tracking its files. Unless you intend to use submodules, keep a single `.git` at the project root.
- **`dubious ownership` errors (`safe.directory`):** In containers, shared servers, or after running commands with `sudo`, Git refuses to operate if `.git` is owned by a different UID than the current user. Fix the directory ownership (`chown -R "$USER":"$USER" .`) rather than bypassing `safe.directory` globally.
