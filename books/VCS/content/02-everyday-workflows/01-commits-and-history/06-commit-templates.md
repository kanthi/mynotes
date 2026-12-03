---
title: 'Commit templates: guide the message before you write it'
---

# Commit templates: guide the message before you write it

A commit template pre-populates `$EDITOR` whenever you run `git commit` without `-m`, `-F`, `-C`, or `-c`. Rather than relying on memory for Conventional Commit prefixes, 50/72-character line limits, or required issue trailers, the template places structure and reminders directly in front of the author at commit time.

## How `commit.template` Works

When `commit.template` is set in Git configuration, `git commit` reads that file into `.git/COMMIT_EDITMSG`, appends the standard status comment block, and opens your configured editor. Any lines starting with the comment character (`#` by default) are stripped before the commit object is created.

Configure a global template for all repositories:

```bash
git config --global commit.template ~/.gitmessage
```

Configure a repository-specific template in `.git/config`:

```bash
git config --local commit.template .gitmessage
```

> [!NOTE]
> `commit.template` is a Git configuration setting, not a tracked file attribute. Committing `.gitmessage` to your repository does not activate it automatically for other clones unless each developer runs `git config commit.template .gitmessage` or a repository setup script configures it.

## Designing a Production `.gitmessage` Template

A well-structured template stays concise enough that authors do not delete it out of frustration, while enforcing subject length, body wrap width, and trailer conventions:

```text
# <type>(<scope>): <imperative summary, max 50 chars>
# |<----  Using a Maximum Of 50 Characters  ---->|

# Explain WHY this change is needed and any non-obvious trade-offs.
# Wrap body lines at 72 characters.
# |<----   Try To Limit Each Line to a Maximum Of 72 Characters   ---->|

# Verification: how was this tested? (unit tests, integration, manual)

# Trailers (remove unused lines):
# Refs: #123
# Co-authored-by: Name <email@example.com>
# Assisted-by: <tool-or-agent>
```

Because every line in this template begins with `#`, an author who writes only a subject and body does not have to manually delete unused prompts—Git strips all `#` lines automatically.

## Sharing Templates Across a Team

Since `.git/config` is never committed, teams enforce shared templates using one of two patterns:

1. **Tracked `.gitconfig` include** wired during repo bootstrap:

```ini
# .gitconfig (tracked in repo root)
[commit]
    template = .gitmessage
[core]
    commentChar = auto
```

Developers enable it once per clone:

```bash
git config --local include.path ../.gitconfig
```

2. **Bootstrap via `mise`, `make`, or `direnv`** that sets `commit.template` and `core.hooksPath` together when entering the repository.

## Comment Characters and `--cleanup` Modes

Git's default comment character `#` collides with Markdown headings (`## Notes`) and bare issue references (`#412 Fix race condition`) at the start of a line—Git silently drops any line starting with `#`.

Set `core.commentChar` to `auto` or `;` to prevent accidental stripping:

```bash
git config commit.commentChar auto
```

With `auto`, Git selects a comment character (`#`, `;`, `@`, `!`, `$`, `%`, `^`, `&`, `*`, `:`) that does not appear at the start of any line in the template.

You can also control how Git cleans up `.git/COMMIT_EDITMSG` via `commit.cleanup` or `--cleanup=<mode>`:

| Mode | Behavior | When to Use |
| :--- | :--- | :--- |
| `default` | Same as `strip` when an editor is used; `whitespace` when `-m`/`-F` is used | Standard interactive workflows |
| `strip` | Removes leading/trailing blank lines, collapses consecutive blank lines, removes comment lines | Enforcing clean formatting even with `-F` |
| `whitespace` | Cleans whitespace/blank lines but keeps `#` lines | Preserving Markdown `#` headings when passed via `-m` |
| `scissors` | Keeps everything above `# ------------------------ >8 ------------------------` and strips below | Generated patches or long diagnostic diffs in the editor |
| `verbatim` | Keeps every character untouched | Machine-generated commits where exact bytes matter |

## Pairing Templates with Hooks

A template guides human authors; hooks enforce the result. A `prepare-commit-msg` hook can inject dynamic context (such as a ticket ID extracted from the branch name `feat/PROJ-42-cache`) directly into `.git/COMMIT_EDITMSG` before the editor opens:

```bash
#!/usr/bin/env sh
# .githooks/prepare-commit-msg
MSG_FILE="$1"
COMMIT_SOURCE="$2"

# Skip when amending, merging, or using -m
[ -n "$COMMIT_SOURCE" ] && exit 0

BRANCH=$(git symbolic-ref --short HEAD 2>/dev/null)
TICKET=$(printf "%s" "$BRANCH" | grep -oE '[A-Z]+-[0-9]+' | head -n 1)

if [ -n "$TICKET" ] && ! grep -q "^Refs: $TICKET" "$MSG_FILE"; then
  git interpret-trailers --in-place --trailer "Refs: $TICKET" "$MSG_FILE"
fi
```

Then pair it with a `commit-msg` hook to validate that the final message conforms to your rules before Git writes the commit object.

## Failure Modes

### `git commit -m` Bypasses `commit.template`

Passing `-m "..."` skips both `$EDITOR` and `commit.template`. If a team relies on templates for DCO `Signed-off-by:` or `Refs:` trailers, developers using `-m` will omit them unless a `commit-msg` hook or CI check validates the final message.

### Unedited Placeholder Text Committed Verbatim

If a template includes uncommented placeholder lines (such as `Why: <fill in>` instead of `# Why: <fill in>`), pressing save-and-quit in `$EDITOR` commits the literal placeholder text into permanent history. Always prefix instructional lines in `.gitmessage` with the comment character so an unedited line is stripped, not committed.

### Relative Paths in `commit.template`

A relative path like `commit.template = .gitmessage` resolves relative to the repository root when running `git commit` inside a normal working tree, but can fail in older tooling or nested scripts if invoked outside the worktree root. Using `~/.gitmessage` for personal templates or `$(git rev-parse --show-toplevel)/.gitmessage` in setup scripts avoids path-resolution surprises.

See [Conventional Commits](02-conventional-commits.md) for message format standards and [Trailers and mailmap](08-trailers-and-mailmap.md) for structured metadata validation.
