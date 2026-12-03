---
title: Theory
---
# Theory: Identity and Config are Data, Not Login

Centralized systems and cloud SaaS tools tie every action to an authenticated session: you log in, and the server stamps your account ID on your work. Git separates **commit metadata**, **transport authentication**, and **cryptographic proof** into three independent layers.

## Three Independent Layers

| Layer | Purpose | Stored Where | Verified By |
| :--- | :--- | :--- | :--- |
| **Commit Identity** | Records `author` and `committer` strings inside the commit object | `.git/objects/` (immutable commit payload) | Nothing by default; matched by email on hosting platforms |
| **Transport Auth** | Proves you are allowed to `fetch` or `push` over the network | SSH agent, OS keychain, or credential helper | Remote Git server during SSH/HTTPS handshake |
| **Commit Signing** | Cryptographically proves who created the commit or tag | Signature header inside the commit/tag object | Local `allowedSignersFile` / GPG keyring, or forge public keys |

### Commits Are Local Data Objects

When you run `git commit`, Git makes no network call and checks no server session. It reads `user.name` and `user.email` from configuration (or `GIT_AUTHOR_NAME` / `GIT_AUTHOR_EMAIL` environment variables), formats them with a timestamp, and hashes the commit object.

```text
tree 4b825dc642cb6eb9a060e54bf8d69288fbee4904
author Ada Lovelace <ada@example.org> 1740000000 +0000
committer Ada Lovelace <ada@example.org> 1740000000 +0000

Initial commit
```

Because `author` and `committer` are part of the hashed commit payload:

- Changing `user.name` or `user.email` affects **only future commits**. Past commits remain unchanged unless you rewrite history, which produces entirely new commit hashes.
- A commit created by one person can be pushed by another (for example, a maintainer pushing a contributor's patch or a CI bot pushing a merge commit).

> [!IMPORTANT]
> Hosting platforms such as GitHub and GitLab attribute commits to user profiles by matching the commit's `email` field against verified email addresses on an account—not by checking who pushed the branch. Without cryptographic signing, anyone can set `user.email` to a colleague's address and push commits that appear under that colleague's avatar.

## Configuration Is Declarative, Not Session State

Git configuration is a layered set of INI-formatted text files (`system`, `global`, `local`, `worktree`) evaluated on every command invocation. There is no background login daemon tracking "who you are."

In production environments where a single machine interacts with both corporate and open-source repositories, separating these layers lets you:

- Use conditional config includes (`includeIf`) to switch `user.email` and signing keys per directory.
- Authenticate over SSH or HTTPS using distinct keys or scoped tokens per host.
- Require signed commits (`commit.gpgsign = true` with `gpg.format = ssh`) so attribution is cryptographically enforced rather than trusted by convention.

## Common Failure Modes

- **Assuming `gh auth login` or `ssh -T` sets your commit identity**: Transport authentication tools configure network credentials, not `user.name` or `user.email`. Always verify `git config user.email` separately.
- **Leaking personal or corporate emails**: Committing before configuring `user.email` lets Git fall back to the OS username and hostname (e.g., `king@workstation.local`). Setting `user.useConfigOnly = true` forces Git to abort with an explicit error instead of guessing.
- **Expecting config edits to fix old commits**: Updating `user.email` after committing does not alter the commit already in `.git/objects/`. If you have not pushed yet, amend the commit with `git commit --amend --reset-author --no-edit`.
