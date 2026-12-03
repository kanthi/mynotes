---
title: 'Ref Name Rules: What git check-ref-format Allows, and Why'
---
# Ref Name Rules: What `git check-ref-format` Allows, and Why

Git references—branches, tags, remote-tracking refs, and custom namespaces—are stored as keys in a ref database (historically files and directories under `.git/refs/`, and optionally binary tables under `.git/reftable/` in Git 2.45+) while simultaneously participating in revision expressions, refspecs, and shell commands. Every restriction enforced by `git check-ref-format` exists to prevent ambiguity with Git's own syntax or corruption on host filesystems.

![Ref name rules and the syntax each one protects](../../../images/diagram-vcs-ref-name-rules.svg)

## The Ten Rules of `git check-ref-format`

When Git creates or validates a ref name, it applies the rules documented in `git-check-ref-format(1)`:

1. **No component may begin with `.` or end with `.lock`.** Leading dots create hidden files and risk `.` or `..` path traversal; `.lock` is reserved for Git's atomic lockfile protocol (`<ref>.lock`).
2. **At least one `/` is required by default.** Qualified refs look like `refs/heads/main`. Single-level names (`HEAD`, `FETCH_HEAD`) are rejected unless `--allow-onelevel` is passed.
3. **No two consecutive dots (`..`).** Reserved for revision ranges (`main..feature`) and symmetric differences (`main...feature`).
4. **No ASCII control characters (`< 0x20`, `0x7f` DEL), space, `~`, `^`, or `:`.** Spaces break whitespace-delimited plumbing output; `~`, `^`, and `:` are revision operators (`HEAD~2`, `HEAD^2`, `HEAD:path`).
5. **No `?`, `*`, or `[`.** Reserved for shell globbing and refspec pattern matching (`+refs/heads/*:refs/remotes/origin/*`).
6. **No consecutive slashes (`//`), no leading `/`, and no trailing `/`.** Prevents empty path components and directory-vs-file ambiguity.
7. **No trailing dot (`.`).** Windows filesystems silently strip trailing dots from filenames, causing refs to collide or disappear.
8. **No `@{` sequence.** Reserved for reflog and upstream selectors (`main@{1}`, `@{u}`).
9. **Cannot be the single character `@`.** `@` is a built-in alias for `HEAD`.
10. **No backslash (`\`).** Windows treats `\` as a path separator, which would split ref components differently across platforms.

## Using `git check-ref-format` in Practice

Always validate branch and tag names in CI pipelines, release scripts, and Git hooks using `git check-ref-format` rather than custom regular expressions.

```bash
# Validate a full ref path (returns exit code 0 if valid, 1 if invalid)
git check-ref-format "refs/heads/feat/oauth-pkce"

# Validate a branch name shorthand (prepends refs/heads/ internally)
git check-ref-format --branch "feat/oauth-pkce"

# Normalize redundant slashes
git check-ref-format --normalize "refs/heads//feat/login"
# Output: refs/heads/feat/login

# Validate a refspec pattern (allows a single *)
git check-ref-format --refspec-pattern "refs/heads/release-*"
```

> [!TIP]
> Use `git check-ref-format --branch "$name"` when validating user-supplied branch names. It checks the exact branch-name constraints and rejects reserved names like `HEAD` or `-` (previous branch shorthand).

## Filesystem Coupling: D/F Conflicts and Case Folding

In the traditional `files` ref backend, a branch named `release/v1` is stored as `.git/refs/heads/release/v1`—meaning `release` is a directory. Because a filesystem path cannot simultaneously be a regular file and a directory, you **cannot** create a branch named `release` while `release/v1` exists (and vice versa).

```bash
mkdir -p /tmp/git-df-demo && cd /tmp/git-df-demo
git init -b main
git commit --allow-empty -m "init"

git branch release/v1
# Fails in the files backend with:
# fatal: cannot lock ref 'refs/heads/release': 'refs/heads/release/v1' exists
git branch release
```

A second hazard occurs on case-insensitive filesystems (default APFS on macOS, NTFS on Windows). In the `files` backend, `refs/heads/Feature` and `refs/heads/feature` map to the same file on disk. One developer on Linux can push both branches, leaving macOS and Windows teammates with a broken ref state where checking out one overwrites the tracking pointer of the other.

> [!NOTE]
> Git 2.45 introduced experimental support for the **reftable** backend (`git init --ref-format=reftable`). Reftable stores refs in binary table files rather than directory trees, eliminating both directory/file (D/F) conflicts and OS case-folding collisions on refs. Until all tooling and hosting environments standardize on reftable, keep branch names lowercase and avoid reusing a prefix as both a folder and a leaf name.

## Common Failure Modes

- **Auto-generated branches from issue titles**: Scripts that convert Jira, Linear, or GitHub issue titles into branch names often fail when titles contain `:` (`fix: auth`), `..` (`v1..v2`), spaces, or trailing dots. Always sanitize and verify with `git check-ref-format --branch`.
- **`.lock` suffix collisions**: Naming a branch `feature/dead.lock` is rejected immediately so it cannot collide with Git's transient `.lock` files during concurrent ref updates.
- **Packed refs masking D/F conflicts temporarily**: Running `git pack-refs --all` moves loose refs into `.git/packed-refs`, which can temporarily hide directory/file issues locally, but creating a new loose ref or pushing to a remote using the `files` backend will still fail.
