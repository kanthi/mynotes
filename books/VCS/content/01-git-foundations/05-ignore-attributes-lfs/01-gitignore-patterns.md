---
title: gitignore Patterns
---

# gitignore Patterns

`.gitignore` tells Git which untracked paths in the working tree to exclude from `git status`, `git add .`, and `git add -A`. Well-structured ignore rules keep build artifacts, dependency caches, and local editor files out of commits without hiding legitimate source files.

## Precedence hierarchy

Git evaluates ignore rules from multiple sources. Rules in a deeper directory override rules in parent directories, and command-line flags override everything:

| Priority | Source | Scope | Committed? |
| :--- | :--- | :--- | :--- |
| 1 (Highest) | Command-line flags (`git add -f`) | Single command | No |
| 2 | `.gitignore` in the file's own directory | That directory and below | Yes |
| 3 | `.gitignore` in parent directories up to repo root | Subtree rooted at that `.gitignore` | Yes |
| 4 | `.git/info/exclude` | Entire local repository | No (personal to this clone) |
| 5 (Lowest) | `core.excludesFile` (default `~/.config/git/ignore`) | All repositories for the user | No (global workstation config) |

> [!TIP]
> **Keep personal tooling out of `.gitignore`.** Put OS and editor files (`.DS_Store`, `Thumbs.db`, `.vscode/`, `.idea/`, `*.swp`) in your global `~/.config/git/ignore` via `git config --global core.excludesFile ~/.config/git/ignore`. Reserve the repository's `.gitignore` for project build outputs (`dist/`, `target/`, `__pycache__/`, `.venv/`).

## Pattern matching rules

Each non-empty, non-comment line in a `.gitignore` file is evaluated relative to the directory containing that `.gitignore` file:

| Pattern | Matches | Does not match | Rule |
| :--- | :--- | :--- | :--- |
| `*.log` | `app.log`, `logs/app.log` | `app.log.bak` | No `/` in pattern: matches basename at any depth |
| `/build/` | `build/` at `.gitignore` level | `src/build/` | Leading `/` anchors to the `.gitignore` directory |
| `docs/*.pdf` | `docs/guide.pdf` | `docs/api/ref.pdf` | `/` in middle anchors to `.gitignore` directory; `*` does not cross `/` |
| `logs/` | Directory `logs/` and all contents | Regular file named `logs` | Trailing `/` matches directories only |
| `**/temp` | `temp`, `a/temp`, `a/b/temp` | `a/temp2` | Leading `**/` matches zero or more directories |
| `cache/**` | Everything inside `cache/` | `cache/` itself (if empty) | Trailing `/**` matches all files and subdirectories inside |
| `a/**/b` | `a/b`, `a/x/b`, `a/x/y/b` | `b`, `a/b/c` | `/**/` matches zero or more intermediate directories |
| `temp?.txt` | `temp1.txt`, `tempa.txt` | `temp10.txt`, `temp/.txt` | `?` matches any single character except `/` |
| `[0-9].tmp` | `0.tmp`, `5.tmp` | `12.tmp` | Character range matches one character |
| `!important.log` | Re-includes `important.log` | — | `!` negates a previous ignore pattern |

### Escaping special characters

- Lines starting with `#` are comments. To ignore a file literally named `#notes.txt`, escape it: `\#notes.txt`.
- Trailing spaces are stripped unless escaped with a backslash (`foo\ `).
- To ignore a file starting with `!`, escape it: `\!important.txt`.

## The negation trap: ignored parent directories

The single most common `.gitignore` bug is trying to un-ignore a file inside an ignored directory:

```gitignore
# BROKEN: Git never descends into build/, so !build/manifest.json is never seen!
build/
!build/manifest.json
```

For performance, **Git does not scan inside a directory once the directory itself is ignored.** Because `build/` is ignored as a whole directory, Git never reads its contents and never evaluates `!build/manifest.json`.

To ignore everything inside `build/` *except* `manifest.json`, ignore the directory's *contents* (`build/*`) rather than the directory itself:

```gitignore
# WORKING: Git enters build/, ignores all children, then re-includes manifest.json
build/*
!build/manifest.json
```

If the file you want to keep is nested deeper, you must un-ignore every intermediate directory along the path:

```gitignore
build/*
!build/assets/
build/assets/*
!build/assets/manifest.json
```

## Debugging ignore rules with `git check-ignore`

Never guess why a file is missing from `git status` or why a `.gitignore` rule isn't matching. Ask Git directly with `git check-ignore -v`:

```bash
# Show the exact file, line number, and pattern matching path/to/file
git check-ignore -v build/output.o
```

```text
.gitignore:14:*.o	build/output.o
```

To see every ignored file currently in your working tree, run:

```bash
git status --ignored
```

## Cleaning ignored files and untracking committed files

### Removing ignored artifacts safely

Use `git clean` with `-X` (ignored files only) and `-n` (dry-run first) to wipe build artifacts without touching untracked source files:

```bash
# Preview which ignored files and directories would be deleted
git clean -ndX

# Delete only ignored files/directories (keeps untracked non-ignored files)
git clean -fdX
```

> [!CAUTION]
> Never run `git clean -fdx` (lowercase `-x`) unless you intend to delete *all* untracked files—including brand-new source files you have not yet staged with `git add`.

### Untracking an already-committed file

If a file like `.env` was committed before being added to `.gitignore`, adding it to `.gitignore` will not untrack it. Remove it from the index while keeping your local copy on disk:

```bash
git rm --cached .env
echo ".env" >> .gitignore
git add .gitignore
git commit -m "Stop tracking .env and add to .gitignore"
```

## Runnable example: testing negation and `git check-ignore`

Run this script to verify the ignored-directory negation trap and inspect `git check-ignore -v` output:

```bash
#!/usr/bin/env bash
set -euo pipefail

repo=$(mktemp -d)
cd "$repo"
git init -q

mkdir -p dist/sub
touch dist/app.js dist/sub/keep.json dist/sub/drop.json

cat <<'EOF' > .gitignore
dist/
!dist/sub/keep.json
EOF

echo "=== Broken: dist/ prevents descending ==="
git check-ignore -v dist/sub/keep.json || true

cat <<'EOF' > .gitignore
dist/*
!dist/sub/
dist/sub/*
!dist/sub/keep.json
EOF

echo "=== Fixed: only dist/sub/keep.json is un-ignored ==="
git status --short --ignored

rm -rf "$repo"
```

## Failure modes and edge cases

1. **Case sensitivity differs across filesystems.** On Linux (`ext4`), `*.LOG` does not match `app.log`; on macOS (`APFS` case-insensitive) or Windows (`NTFS`), Git honors `core.ignorecase` and may treat them as matching. Always write patterns in the exact case your build tools produce.
2. **Storing secrets in `.gitignore` is not secret protection.** `.gitignore` only prevents accidental `git add .` of untracked files; it does not scrub secrets already in history or block `git add -f`. Use pre-commit secret scanners and push protection alongside `.gitignore`.
3. **Trailing whitespace silently breaks rules.** An accidental space after `*.log ` matches files ending in `.log ` (with a space), not `.log`.
