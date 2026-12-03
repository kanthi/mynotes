---
title: What Not to Commit
---

# What Not to Commit

Every Git commit stores a complete, immutable snapshot in `.git/objects/`. Deleting a file in a later commit removes it from the latest `HEAD` tree, **not** from repository history. Anyone who clones or fetches the repository receives every secret, credential, or multi-megabyte binary ever committed unless history is rewritten and invalidated across all clones.

## Categories of Artifacts to Exclude

| Category | Examples | Why It Causes Incidents | Correct Alternative |
| :--- | :--- | :--- | :--- |
| Secrets & credentials | `.env`, `*.pem`, `*.key`, API tokens, `kubeconfig` | Permanent exposure in `.git/objects` and forks | Secret managers, `.env.example` templates |
| Build outputs | `dist/`, `build/`, `target/`, `*.o`, `*.whl` | Merge conflicts, repo bloat, non-reproducible diffs | CI artifact registries, release tarballs |
| Dependency caches | `node_modules/`, `.venv/`, `__pycache__/` | Tens of thousands of noisy files; OS-specific binaries | Committed lockfiles (`package-lock.json`, `uv.lock`) |
| Local IDE & OS state | `.DS_Store`, `Thumbs.db`, `.idea/`, personal `.vscode/` | Pollutes diffs with developer-specific paths | Global `core.excludesFile` |
| Infrastructure state | `terraform.tfstate`, `*.tfstate.backup` | Often contains plaintext DB passwords and keys | Remote encrypted state backends (S3, Consul) |
| Large binary assets | Video, raw datasets, VM images, `*.zip`, `*.tar.gz` | Slows every `git clone` permanently | Git LFS or object storage (S3/GCS) |

> [!NOTE]
> Lockfiles (`package-lock.json`, `Cargo.lock`, `go.sum`, `poetry.lock`) **should** be committed for applications so builds remain deterministic. Exclude the installed dependency directories (`node_modules/`, `target/`, `.venv/`), not the lockfiles.

## Defense-in-Depth Guardrails

Relying on developer discipline alone fails under deadline pressure. Production repositories enforce three layers of protection:

### Layer 1: Ignore Rules

Maintain a strict project `.gitignore` for build and dependency paths, and a personal global excludes file (`~/.config/git/ignore`) for OS and editor files. See [.gitignore in Depth](06-gitignore.md).

### Layer 2: Pre-Commit Secret Scanning

Run automated secret scanners locally before a commit object is even created. Tools such as `gitleaks` or `trufflehog` inspect staged diffs for high-entropy strings and known token prefixes (`ghp_`, `AKIA`, `sk_live_`):

```bash
# Example .git/hooks/pre-commit check with gitleaks
#!/usr/bin/env bash
set -euo pipefail
gitleaks protect --staged --verbose
```

Managed hook frameworks (such as `pre-commit` with `.pre-commit-config.yaml`) standardize these checks across engineering teams.

### Layer 3: Server-Side Push Protection

Enable **Push Protection** on your Git host (GitHub, GitLab, or a server-side `pre-receive` hook). Server-side checks reject `git push` before a secret reaches shared branches, even if a developer bypassed local hooks with `git commit --no-verify`.

## Incident Response When a Secret Is Committed

Treat any committed secret as compromised immediately—especially if pushed to a remote or CI runner.

1. **Rotate and revoke the credential first.** Removing a key from Git does not undo exposure to logs, forks, or automated scrapers.
2. **If unpushed and in the latest commit only:** remove the file, ignore it, and amend the commit:

   ```bash
   git rm --cached .env
   echo ".env" >> .gitignore
   git add .gitignore
   git commit --amend --no-edit
   ```

3. **If buried in older commits or already pushed:** rewrite history with `git filter-repo` (never `git filter-branch`), force-push all branches and tags, and instruct collaborators to re-clone or reset onto the rewritten history.

> [!CAUTION]
> Never assume `git commit --amend` or `git rebase` erases a secret from a remote repository once pushed. Pull request refs, CI caches, and forks retain the original commit SHA until platform administrators purge them. Rotation is mandatory.
