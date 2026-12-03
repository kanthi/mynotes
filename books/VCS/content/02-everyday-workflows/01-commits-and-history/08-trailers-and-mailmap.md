---
title: 'Trailers and mailmap: keeping agent commits honest'
---

# Trailers and mailmap: keeping agent commits honest

Every Git commit carries two separate attribution layers: the commit header (`author` and `committer`) and the trailer block at the bottom of the commit message (`Key: Value` lines such as `Co-authored-by:` or `Assisted-by:`). Git cryptographically hashes both layers into the commit ID, but Git does not verify whether either layer is truthful. Keeping human, CI bot, and AI coding-agent commits honest requires clear attribution rules, local hooks for fast feedback, a required server-side CI range check, and `.mailmap` for clean read-time reporting.

![Commit header identities and the trailer block, checked locally by a hook, on the server by a range check, and read through .mailmap](../../../images/diagram-commit-identity-trailers.svg)

## Header Identities vs. Message Trailers

A commit header contains exactly one `author` and one `committer`, each with a name, email, and timestamp:

- **`author`**: Who wrote the change (or the primary agent/human that produced the patch).
- **`committer`**: Who recorded the commit into the repository (for example, the human engineer reviewing and committing an agent's patch, or the merge bot rebasing a pull request).

When multiple people—or a human and an AI coding agent—collaborate on a single commit, the header cannot represent more than one author. Structured **trailers** in the final paragraph of the commit message solve this:

```text
feat(billing): handle idempotent webhook retries

Store the provider event ID in a unique index before applying balance
updates so duplicate deliveries return 200 without double-charging.

Assisted-by: desk-bot 2.3
Co-authored-by: Kanthi N <kanthi@example.com>
Signed-off-by: Kanthi N <kanthi@example.com>
```

> [!IMPORTANT]
> Git's trailer parser only recognizes `Key: Value` lines in the **last paragraph** of the commit message. Leaving a blank line between `Assisted-by:` and `Co-authored-by:` turns `Assisted-by:` into ordinary body text, causing `git interpret-trailers --parse` and forge UIs to miss it.

## Manipulating Trailers with `git commit --trailer` and `git interpret-trailers`

Since Git 2.32, `git commit` accepts `--trailer` directly, delegating formatting to `git interpret-trailers` so spacing and placement stay valid:

```bash
git commit -m "fix(auth): reject expired refresh tokens" \
  --trailer "Assisted-by: desk-bot 2.3" \
  --trailer "Refs: SEC-118"
```

For scripts, hooks, and bulk tooling, invoke `git interpret-trailers` directly. It parses existing trailers, avoids duplicates when configured, and inserts new trailers into the final paragraph:

```bash
# Parse only the trailer block from HEAD
git log -1 --format=%B | git interpret-trailers --parse

# Add a trailer in-place to a message file only if that key is missing
git interpret-trailers --in-place \
  --if-missing=add \
  --if-exists=doNothing \
  --trailer "Signed-off-by: $(git config user.name) <$(git config user.email)>" \
  .git/COMMIT_EDITMSG
```

## Attribution Rules for Agent and Automation Commits

In 2025–2026 engineering teams, AI agents and automated bots routinely open branches and generate patches. Unchecked agent commits create two problems:

1. **Impersonation**: An agent running under a developer's local `user.name` and `user.email` looks indistinguishable from human-authored code in `git log` and audit trails.
2. **Phantom emails**: Agents inventing noreply addresses or inconsistent display names fragment `git shortlog` and break compliance checks.

Adopt an explicit policy:

- **Agent-authored commits** (where the agent ran autonomously and a human reviewed/committed): set `GIT_AUTHOR_NAME` / `GIT_AUTHOR_EMAIL` to the bot identity (or use `Assisted-by: <agent-name> <version>` when the human drove the session), keep the human as `committer`, and require `Signed-off-by:` or `Co-authored-by:` from the responsible engineer.
- **Human-authored commits with AI assistance**: keep the human as `author` and `committer`, and append `Assisted-by:` (or `Generated-by:` for generated scaffolding).

## Enforcing Honesty: Local Hook + Required CI Gate

A local `commit-msg` hook gives immediate feedback before a bad commit enters local history:

```bash
#!/usr/bin/env sh
# .githooks/commit-msg
MSG_FILE="$1"

# Extract commit trailers using Git's own parser
TRAILERS=$(git interpret-trailers --parse < "$MSG_FILE")

# Example rule: bot authors must include a human Co-authored-by or Signed-off-by
AUTHOR_EMAIL=$(git var GIT_AUTHOR_IDENT | sed -n 's/.*<\([^>]*\)>.*/\1/p')
case "$AUTHOR_EMAIL" in
  *bot@*|*noreply*)
    if ! printf "%s\n" "$TRAILERS" | grep -qE '^(Co-authored-by|Signed-off-by): .+ <.+@.+>'; then
      echo "error: bot-authored commits require a human Co-authored-by or Signed-off-by trailer" >&2
      exit 1
    fi
    ;;
esac
```

Local hooks are strictly advisory because any user or tool can pass `git commit --no-verify` or skip installing hooks. The real enforcement boundary is a **required CI range check** on the server that inspects every commit in the pull request range (`origin/main..HEAD`):

```bash
#!/usr/bin/env sh
# ci/check-commit-trailers.sh
set -eu

BASE_REF="${1:-origin/main}"
FAIL=0

for SHA in $(git rev-list "${BASE_REF}..HEAD"); do
  AUTHOR_EMAIL=$(git log -1 --format="%ae" "$SHA")
  TRAILERS=$(git log -1 --format="%B" "$SHA" | git interpret-trailers --parse)

  case "$AUTHOR_EMAIL" in
    *bot@*|*noreply*)
      if ! printf "%s\n" "$TRAILERS" | grep -qE '^(Co-authored-by|Signed-off-by): .+ <.+@.+>'; then
        echo "FAIL $SHA: bot author ($AUTHOR_EMAIL) missing human Co-authored-by/Signed-off-by trailer" >&2
        FAIL=1
      fi
      ;;
  esac
done

exit "$FAIL"
```

## Canonicalizing Display Identities with `.mailmap`

Once commits are merged to `main`, rewriting history to fix a misspelled name, an old corporate email, or a noisy bot alias would invalidate every downstream hash and signature. Instead, place a `.mailmap` file at the repository root. Git reads `.mailmap` at display time without altering any commit object.

```text
# Canonical Name <canonical@email> <old-or-alias@email>
Kanthi N <kanthi@example.com> <kanthi@old-laptop.local>
Kanthi N <kanthi@example.com> Kanthi <kanthi+work@example.com>

# Collapse multiple bot versions or runner emails under one display identity
desk-bot <bot@noreply.example.com> desk-bot-v2 <bot-v2@noreply.example.com>
desk-bot <bot@noreply.example.com> <runner-42@ci.internal>
```

Test mappings with `git check-mailmap` and inspect the cleaned summary with `git shortlog`:

```bash
git check-mailmap "Kanthi <kanthi+work@example.com>"
git shortlog -sn --no-merges
```

> [!NOTE]
> `git shortlog` and `git blame` apply `.mailmap` by default. `git log` requires `--use-mailmap` (or `git config log.mailmap true`) to display mapped names and emails.

## Failure Modes

### Relying Only on `commit-msg` Hooks

Treating a local hook as a security control fails the moment an automated script runs `git commit --no-verify` or a contributor clones without enabling `core.hooksPath`. Always back local hooks with a required server-side CI range check.

### Blank Lines Splitting the Trailer Block

Appending text below a trailer (such as a `---` divider or a footnote) turns the trailers above it into plain body paragraphs. Always inspect automated commit messages with `git log -1 --format="%B" | git interpret-trailers --parse` in CI rather than grepping raw commit bodies.

### Rewriting Public History Instead of Using `.mailmap`

Running history-rewriting tools on a shared `main` branch to normalize an author email breaks every collaborator's local clone and invalidates GPG/SSH commit signatures. Use `.mailmap` for all post-merge identity cleanup.

See [Commit Templates](06-commit-templates.md) for pre-populating trailers interactively and [Reading a Commit with git show](09-git-show.md) for inspecting commit headers and trailers.
