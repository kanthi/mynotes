---
title: ".gitignore in Depth"
---

# .gitignore in Depth

Git classifies every file in a working tree into one of three states: tracked, untracked, or ignored. Ignore rules prevent build artifacts, dependency caches, and local environment files from cluttering `git status` or accidentally entering the staging area via `git add .`.

## Precedence and Evaluation Hierarchy

Git evaluates ignore patterns from multiple sources in a strict precedence order. When a path matches patterns in more than one source, the **last** matching pattern wins (with deeper directory `.gitignore` files overriding shallower ones):

1. **Command-line flags** passed directly to plumbing commands such as `git ls-files --exclude=...`.
2. **`.gitignore` in the same directory** as the path being evaluated, preceded by `.gitignore` files in each parent directory up to the repository root.
3. **`.git/info/exclude`** inside the local repository (never committed; scoped to one clone).
4. **Global excludes file**, configured via `core.excludesFile` (defaults to `$XDG_CONFIG_HOME/git/ignore` or `~/.config/git/ignore`).

```text
Lowest precedence
  ├── ~/.config/git/ignore          (global user rules: OS/editor files)
  ├── .git/info/exclude             (local repo-only rules: personal scripts)
  ├── <repo>/.gitignore             (shared project rules)
  └── <repo>/sub/dir/.gitignore     (directory-scoped overrides)
Highest precedence
```

> [!NOTE]
> Commit project-wide rules (compiled outputs, dependency directories, language caches) to `.gitignore`. Keep personal editor swap files, OS metadata (`.DS_Store`, `Thumbs.db`), and local scratch directories in `~/.config/git/ignore` or `.git/info/exclude`.

## Pattern Semantics

Git matches `.gitignore` lines using `fnmatch`-style wildcards with Git-specific extensions:

| Pattern | Matches | Does Not Match |
| :--- | :--- | :--- |
| `*.log` | `app.log`, `logs/app.log` | `app.log.bak` |
| `/build` | `build` at the `.gitignore` level | `src/build` |
| `build/` | Any directory named `build` anywhere | A regular file named `build` |
| `**/temp` | `temp`, `a/temp`, `a/b/temp` | `a/temporary` |
| `docs/**/*.pdf` | `docs/a.pdf`, `docs/v1/a.pdf` | `src/docs/a.pdf` |
| `!important.log` | Negates an earlier `*.log` ignore | Files inside an ignored directory |

### Anchoring and Directory Slashes

- A **leading `/`** anchors the pattern to the directory containing that `.gitignore` file. `/dist/` ignores `dist/` at the root but leaves `packages/api/dist/` tracked.
- A **pattern without a `/` anywhere** (except a trailing `/`) matches the basename at any depth. `*.pyc` ignores Python bytecode in every subdirectory.
- A **trailing `/`** restricts the match to directories. `logs/` ignores a directory named `logs` and everything inside it, while allowing a regular file named `logs` to be tracked.

### Negation and the Parent-Directory Trap

Prefixing a pattern with `!` re-includes paths that an earlier pattern excluded. However, **Git does not traverse into an ignored directory**. If a parent directory is ignored, negating a file inside it has no effect because Git never descends into that directory to evaluate child rules.

```gitignore
# Broken: Git skips build/ entirely and never sees !build/release.bin
build/
!build/release.bin

# Correct: ignore contents of build/, not the directory itself
build/*
!build/release.bin
```

If subdirectories exist inside `build/`, un-ignore the intermediate directories explicitly before un-ignoring the nested target file:

```gitignore
build/*
!build/artifacts/
build/artifacts/*
!build/artifacts/release.bin
```

### Escaping Special Characters

- Lines starting with `#` are comments; blank lines are ignored.
- Escape literal `#` or `!` at the start of a filename with a backslash (`\#notes.txt`, `\!important.txt`).
- Trailing spaces are stripped unless escaped (`foo\ `).

## Debugging Rules with `git check-ignore`

When a file is unexpectedly ignored or tracked, `git check-ignore -v` reports the exact file, line number, and pattern responsible:

```bash
mkdir -p /tmp/ignore-lab/src/cache && cd /tmp/ignore-lab
git init -q

cat <<'EOF' > .gitignore
*.log
!keep.log
src/cache/
EOF

touch debug.log keep.log src/cache/data.bin
git check-ignore -v debug.log keep.log src/cache/data.bin
```

```text
.gitignore:1:*.log      debug.log
.gitignore:2:!keep.log  keep.log
.gitignore:3:src/cache/ src/cache/data.bin
```

Notice that `keep.log` appears in the output with the `!keep.log` rule—indicating the negation rule matched and allowed the file. Passing `--non-matching` (`-n`) with `-v` also prints paths that matched no rule at all.

## The Tracked-File Trap

`.gitignore` applies **only to untracked files**. If a file was committed before its pattern was added to `.gitignore`, Git continues to track and diff modifications to that file.

### Auditing Tracked Files That Should Be Ignored

List every tracked file in the index that matches current ignore rules:

```bash
git ls-files -ci --exclude-standard
```

### Removing Already-Tracked Files Without Deleting Them Locally

Use `git rm --cached` (covered in [git rm and git mv](08-rm-and-mv.md)) to remove the file from the index while keeping it in your working tree:

```bash
git rm --cached .env
git commit -m "chore: stop tracking .env"
```

> [!WARNING]
> Avoid `git update-index --assume-unchanged` or `--skip-worktree` as a substitute for `.gitignore` on shared config files. Neither flag propagates to other clones, and `git pull` or `git switch` will abort with a dirty-tree error if upstream modifies that tracked file. Use a committed template (such as `.env.example`) paired with an ignored `.env` instead.

## Production Setup: Global vs. Project Rules

Configure a global excludes file once per workstation so personal tooling never leaks into project `.gitignore` files:

```bash
mkdir -p ~/.config/git
cat <<'EOF' >> ~/.config/git/ignore
.DS_Store
Thumbs.db
*.swp
*.swo
.vscode/
.idea/
EOF

git config --global core.excludesFile ~/.config/git/ignore
```

Keep project `.gitignore` focused on deterministic build outputs, dependency directories, and test artifacts. For deeper pattern-matching edge cases and `.gitattributes` integration, see [gitignore patterns](../05-ignore-attributes-lfs/01-gitignore-patterns.md).
