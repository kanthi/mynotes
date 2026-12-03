---
title: 'Advanced git log: grep, path, and pretty formats'
---

# Advanced git log: grep, path, and pretty formats

Default `git log` output is verbose and unfiltered. Production debugging—finding when a regression landed, extracting release notes, or piping commit metadata into CI scripts—requires combining metadata filters, pathspec operators, and custom format strings.

## Filtering by Commit Metadata

Git evaluates metadata filters using regular expressions (POSIX Basic Regular Expressions by default; pass `-E` for Extended Regex or `-F` for fixed strings).

| Flag | Targets | Example |
| :--- | :--- | :--- |
| `--author=<pattern>` | Author name or email | `git log --author="alice@"` |
| `--committer=<pattern>` | Committer name or email | `git log --committer="GitHub"` |
| `--grep=<pattern>` | Commit message body/subject | `git log --grep="CVE-2025"` |
| `--since=<date>` / `--after=` | Commits newer than date | `git log --since="2 weeks ago"` |
| `--until=<date>` / `--before=` | Commits older than date | `git log --until="2026-01-15"` |
| `--no-merges` / `--merges` | Exclude or show only merges | `git log --no-merges` |
| `-n <count>` | Limit number of commits | `git log -n 20` |

### Multiple `--grep` Flags: OR vs. AND

By default, passing multiple `--grep` flags matches commits containing **any** of the patterns (logical `OR`). Add `--all-match` to require **all** patterns (logical `AND`), or `-i` (`--regexp-ignore-cases`) for case-insensitive matching:

```bash
# Matches commits mentioning BOTH "timeout" AND "retry" (case-insensitive)
git log -i --grep="timeout" --grep="retry" --all-match --oneline
```

> [!NOTE]
> `--grep` searches **commit messages**, not code changes. To search for commits that added or removed a specific string or regex in the diff itself, use `-S` or `-G` (covered in [Pickaxe and follow](05-pickaxe-and-follow.md)).

## Pathspec Filtering and Exclusions

Always place `--` before file or directory arguments. Without `--`, a path that shares its name with a branch or tag triggers an ambiguity error (`fatal: ambiguous argument 'docs': both revision and filename`).

```bash
# Show commits touching src/api/ on main, excluding test files
git log main -- 'src/api/' ':(exclude)*_test.go'
```

Common pathspec magic signatures (quote them to prevent shell glob expansion):

- `':(exclude)pattern'` or `':!pattern'`: Exclude matching paths from the query.
- `':(glob)**/*.yaml'`: Use `**` recursive globbing instead of Git's default prefix matching.
- `':(icase)readme*'`: Case-insensitive path matching.

To track a single file across renames, add `--follow`:

```bash
git log --follow --oneline -- src/core/engine.rs
```

## Custom Formatting with `--format`

`--format=<string>` (alias for `--pretty=format:<string>`) controls exact output layout for human inspection or shell/CI parsing.

### Essential Placeholders

| Placeholder | Meaning | Example Output |
| :--- | :--- | :--- |
| `%H` / `%h` | Full / abbreviated commit hash | `a1b2c3d4...` / `a1b2c3d` |
| `%T` / `%t` | Full / abbreviated tree hash | `9f8e7d6c...` |
| `%an` / `%ae` | Author name / email | `Ada Lovelace` / `ada@example.org` |
| `%ad` / `%ar` | Author date / relative date | `2026-03-10` / `3 days ago` |
| `%cs` | Committer date in `YYYY-MM-DD` | `2026-03-10` |
| `%s` | Commit subject (first line) | `fix: handle nil pointer` |
| `%b` | Commit body | *(multi-line description)* |
| `%d` | Ref names (branches, tags) | `(HEAD -> main, tag: v1.4.0)` |
| `%C(auto)` | Automatic terminal coloring | *(ANSI color codes)* |

### Runnable Examples

Compact colored graph for terminal review:

```bash
git log --graph --abbrev-commit --decorate \
  --format='%C(yellow)%h%C(reset) %C(green)(%cs)%C(reset) %s %C(bold blue)<%an>%C(reset)%C(auto)%d%C(reset)' \
  -n 15
```

Machine-readable tab-separated output for scripting (using `%x09` for literal tab and `--date=iso-strict`):

```bash
git log -n 10 --date=iso-strict \
  --format='%H%x09%ad%x09%ae%x09%s'
```

> [!TIP]
> When parsing `git log` output in scripts where commit subjects or bodies might contain newlines or tabs, use `-z` (NUL-byte record separation) with `%x00` field delimiters instead of line-based `awk` or `cut`.

## Failure Modes

- **Ambiguous arguments without `--`**: `git log v1.0` inspects history up to tag `v1.0`; `git log -- v1.0` inspects history of a file named `v1.0`. Always use `--` before paths.
- **Unquoted pathspec globs**: Running `git log -- *.py` without quotes lets the shell expand `*.py` to files currently in the working directory, missing deleted `.py` files and subdirectories. Quote globs as `'*.py'` so Git evaluates them across history.
- **Forgetting `--follow` limits**: `--follow` works on **one file path at a time** and only detects renames if content similarity exceeds the rename threshold (50% by default; adjust with `-M20%`).
