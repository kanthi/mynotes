---
title: 'gitattributes: text, binary, eol, and drivers'
---

# gitattributes: text, binary, eol, and drivers

While `.gitignore` controls which untracked paths Git omits from the index, `.gitattributes` controls how Git processes tracked paths during checkout, staging, diffing, merging, and archiving. Every rule in `.gitattributes` attaches named attributes to path patterns, giving repositories deterministic cross-platform behavior regardless of each developer's local `core.autocrlf` or OS defaults.

## Attribute Precedence and Pattern Matching

Git evaluates attribute rules in order from lowest to highest precedence:

1. System attributes (`$(prefix)/etc/gitattributes`)
2. Global user attributes (`core.attributesFile`, defaulting to `$XDG_CONFIG_HOME/git/attributes` or `~/.config/git/attributes`)
3. Repository-local attributes (`.git/info/attributes`, untracked)
4. Tracked `.gitattributes` files from the repository root down to the directory containing the target path

Within any single file, **the last matching line wins**. Unlike `.gitignore`, `.gitattributes` patterns do not support directory-only trailing slashes (`dir/`) or negation (`!pattern` is a syntax error or literal match depending on context). Instead, you override an earlier rule by adding a more specific pattern below it and explicitly unsetting or resetting the attribute.

Each attribute in a rule takes one of four states:

| Syntax | State | Meaning |
| :--- | :--- | :--- |
| `attr` | Set (`true`) | Enables the boolean attribute |
| `-attr` | Unset (`false`) | Explicitly disables the attribute |
| `attr=value` | Value | Assigns a string value (for example, `eol=lf`) |
| `!attr` | Unspecified | Removes any prior setting so Git falls back to defaults |

Verify which attributes apply to any path using `git check-attr`:

```bash
git check-attr --all -- src/main.go assets/logo.png scripts/deploy.sh
```

```text
src/main.go: diff: go
src/main.go: text: set
src/main.go: eol: lf
assets/logo.png: binary: set
assets/logo.png: diff: unset
assets/logo.png: merge: unset
assets/logo.png: text: unset
scripts/deploy.sh: text: set
scripts/deploy.sh: eol: lf
```

## Line Endings: text, eol, and core.autocrlf

Line-ending corruption occurs when Windows tools write CRLF (`\r\n`) into files that Linux/macOS tools expect to use LF (`\n`), producing noisy whole-file diffs and broken shell scripts (`#!/usr/bin/env bash^M: bad interpreter`).

Git separates **storage normalization** (what enters the object database) from **working-tree checkout** (what lands on disk):

- `text` (set): Git normalizes line endings to LF when staging blobs into the index and converts LF to the configured working-tree line ending on checkout.
- `text=auto`: Git guesses whether a file is text by inspecting the first 8,000 bytes for NUL bytes. If it is text, Git normalizes it; if it contains NUL bytes, Git treats it as binary.
- `-text`: Disables all line-ending conversion on both checkin and checkout.
- `eol=lf` / `eol=crlf`: Forces a specific working-tree line ending on checkout **and implies `text`** (normalization to LF on checkin).

> [!IMPORTANT]
> Setting `* text=auto` in a repository's root `.gitattributes` overrides individual developers' `core.autocrlf` settings for tracked text files, eliminating "works on my machine" CRLF diffs across Linux, macOS, and Windows/WSL teams.

A production-grade `.gitattributes` baseline enforces LF for Unix scripts, source code, and lockfiles while preserving CRLF for Windows-native files:

```gitattributes
# Default: auto-detect text and normalize to LF in the object database
* text=auto eol=lf

# Explicitly mark source and config formats as text with LF
*.go    text eol=lf diff=golang
*.py    text eol=lf diff=python
*.rs    text eol=lf diff=rust
*.ts    text eol=lf
*.sh    text eol=lf
*.yml   text eol=lf
*.yaml  text eol=lf
*.json  text eol=lf
*.md    text eol=lf diff=markdown
Dockerfile text eol=lf
Makefile   text eol=lf

# Windows-only scripts and solutions require CRLF on checkout
*.bat   text eol=crlf
*.cmd   text eol=crlf
*.ps1   text eol=crlf
*.sln   text eol=crlf
```

### Renormalizing an Existing Repository

Adding `* text=auto eol=lf` to `.gitattributes` does not rewrite blobs already stored in the index or HEAD. If historical commits contain CRLF blobs, `git status` may immediately report unmodified files as dirty, or checkout behavior may remain inconsistent until the index is renormalized:

```bash
# 1. Ensure your working tree has no uncommitted edits
git status

# 2. Re-stage all tracked files according to the new .gitattributes rules
git add --renormalize .

# 3. Inspect what changed (only files whose stored blobs had CRLF will appear)
git status
git diff --cached --shortstat

# 4. Commit the normalized blobs
git commit -m "chore: normalize line endings per .gitattributes"
```

> [!WARNING]
> Running `git add --renormalize .` rewrites the blobs in a new commit, which means `git blame` on affected lines will point to the renormalization commit unless you list its SHA in `.git-blame-ignore-revs`. See [Blame Through Reformats](../04-inspecting-history/08-blame-through-reformats.md) for configuring ignore-revs.

## Binary Files and Built-In Macros

The `binary` attribute is a built-in macro equivalent to `-diff -merge -text`. When applied to a path:

1. `-diff`: `git diff` prints `Binary files a/... and b/... differ` instead of dumping unreadable escape sequences.
2. `-merge`: During a 3-way merge conflict, Git skips line-based merging and leaves the conflict markerless so you resolve it with `git checkout --ours` or `--theirs`.
3. `-text`: Git never alters `\r\n` bytes inside the file.

Declare binary formats explicitly rather than relying on Git's 8 KB NUL-byte heuristic, which can misclassify UTF-16 files or header-heavy binaries:

```gitattributes
*.png   binary
*.jpg   binary
*.webp  binary
*.pdf   binary
*.woff2 binary
*.sqlite binary
*.wasm  binary
*.tar.gz binary
```

## Diff Drivers and Merge Drivers

### Language-Aware Diff Hunk Headers

By default, `git diff` looks backward from a changed line for a generic C-like function header to display in the `@@ ... @@` hunk context. Setting `diff=<driver>` selects one of Git's built-in regex patterns for hunk headers (`golang`, `python`, `rust`, `markdown`, `html`, `css`, `cpp`, `java`, `bash`, `tex`, and more).

Compare the hunk header of a Go method diff with and without `*.go diff=golang`:

```text
# Without diff=golang:
@@ -42,6 +42,7 @@ type Server struct {

# With diff=golang:
@@ -42,6 +42,7 @@ func (s *Server) ListenAndServe() error {
```

### Custom Textconv Diff Drivers

For structured binary or compressed files (such as `.plist`, `.docx`, `.sqlite`, or encrypted secrets via `sops`), you can define a `textconv` filter in `.git/config` or `~/.gitconfig` and bind it in `.gitattributes`. Git runs `textconv` before computing diffs, rendering human-readable output without altering the stored binary object.

```gitattributes
# .gitattributes (tracked in repo)
*.sqlite diff=sqlite3
```

```bash
# Local or global Git config (not tracked in .gitattributes for security)
git config diff.sqlite3.textconv "sqlite3 \$1 .dump"
```

> [!CAUTION]
> Git intentionally splits driver definitions (`.gitattributes` in the repo) from executable commands (`.git/config` or `~/.gitconfig` on the machine). Never blindly copy untrusted `diff.*.textconv` or `merge.*.driver` commands into your config, because Git executes them in a shell when you run `git diff` or `git merge`.

### Custom Merge Drivers

Built-in merge drivers handle common conflict behaviors without external scripts:

- `merge=text`: Standard 3-way line-based merge (default for text files).
- `merge=binary`: Keeps the current branch's version (`ours`) and marks a conflict.
- `merge=union`: Keeps lines from both branches in conflict hunks instead of inserting `<<<<<<<` / `>>>>>>>` markers. Useful only for append-only files like `CHANGELOG` or unordered lists where line order does not break syntax.

For generated lockfiles or schema files, a custom merge driver in `.git/config` can regenerate the file or prefer one side automatically:

```gitattributes
# .gitattributes
uv.lock binary
package-lock.json merge=ours
```

Note that Git does not ship a built-in `ours` merge driver by default; you must define it in local config (`git config merge.ours.driver true`) or handle lockfile conflicts explicitly via regeneration (`npm install`, `uv lock`).

## Clean and Smudge Filters

Clean and smudge filters transform file content as it moves between the working tree and the object database:

- **Clean filter**: Runs when staging (`git add`), transforming working-tree content into canonical repository content.
- **Smudge filter**: Runs when checking out (`git checkout`, `git switch`), transforming repository content into working-tree content.

```text
Working Tree  ──(clean filter)──▶  Index / Object Database
Working Tree  ◀─(smudge filter)──  Index / Object Database
```

Common uses include stripping notebook cell outputs (`nbstripout` as a clean filter for `*.ipynb`) and [Git LFS](04-git-lfs.md) pointer substitution.

```gitattributes
# .gitattributes
*.ipynb filter=nbstripout
```

```bash
# Local config setup
git config filter.nbstripout.clean "nbstripout"
git config filter.nbstripout.smudge "cat"
```

## Failure Modes and Verification

| Failure Mode | Symptom | Root Cause | Fix |
| :--- | :--- | :--- | :--- |
| Phantom modified files | `git status` shows unmodified files as dirty right after clone | Repo blobs have CRLF while `.gitattributes` enforces `text` / `eol=lf` | Run `git add --renormalize .` and commit |
| Broken shell scripts | `env: 'bash\r': No such file or directory` on Linux/containers | Windows checkout wrote CRLF into `*.sh` without `eol=lf` | Add `*.sh text eol=lf` and renormalize |
| Unreadable binary diffs | Terminal garbled by `git diff` on `.wasm` or UTF-16 `.csv` | Missing `binary` attribute; heuristic misclassified file | Add `*.ext binary` to `.gitattributes` |
| Unapplied rule | `git check-attr` shows unexpected value | Earlier broad rule or later overriding rule in `.gitattributes` | Reorder rules so specific patterns appear last |

Always verify attribute resolution on representative files after editing `.gitattributes`:

```bash
git check-attr text eol diff merge binary -- scripts/build.sh assets/icon.png go.mod
```
