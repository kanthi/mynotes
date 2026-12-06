---
title: Secrets Detection
---

# Secrets Detection

Committing an API key, private certificate, or database password to a Git repository—and then removing it in a follow-up commit—leaves the secret permanently readable in the commit history. Automated bots continuously scrape public repositories and forge event streams, harvesting leaked cloud credentials within seconds of a push.

## Why `git rm` and `.gitignore` Do Not Remove Secrets

Git's object model is append-only. Deleting a file in a later commit creates a new tree object that omits the file, while the original blob remains reachable through the previous commit SHA:

```bash
# Even after "removing" .env in commit B, anyone with clone access can read commit A:
git log -p -S "AKIA" --all
```

Furthermore, `.gitignore` only prevents *untracked* files from being staged by `git add`. If a file was already tracked, adding it to `.gitignore` does not stop Git from tracking changes to it or purge it from prior commits. Even after force-pushing rewritten history, copies of the leaked blob may linger in:

- Server-side pull request refs (`refs/pull/*/head` or `refs/merge-requests/*/head`), which are hidden from normal clones but fetchable by SHA.
- Developer clones, CI runner caches, and forks created before the rewrite.
- Forge web caches and search indexes.

## How Detection Engines Work

Modern secret scanners (`gitleaks`, `trufflehog`, GitHub Secret Scanning) combine four layers to catch real credentials while minimizing false positives on test data:

1. **Pattern matching**: High-precision regexes for structured token prefixes (`ghp_`, `github_pat_`, `AKIA`, `xoxb-`, `sk_live_`, `-----BEGIN OPENSSH PRIVATE KEY-----`).
2. **Shannon entropy scoring**: Measures randomness in strings assigned to sensitive variable names (`secret`, `token`, `password`, `api_key`). Base64 or hex strings exceeding ~4.5 bits/character trigger inspection.
3. **Contextual filtering**: Rejects obvious placeholders (`EXAMPLE`, `changeme`, `000000`, `<INSERT_KEY>`) and test fixture paths when configured.
4. **Live validity verification**: Tools like `trufflehog --only-verified` safely query provider APIs (e.g., AWS STS `GetCallerIdentity`, GitHub `/user`, Slack `auth.test`) to confirm whether a detected credential is active, prioritizing live exposures over revoked historical strings.

## Defense-in-Depth Scanning Pipeline

No single scanning stage catches every leak; combine client-side, server-side, and continuous scanning:

### 1. Developer Workstation (Pre-Commit)

Block accidental commits locally before objects are created. Install `gitleaks` via the `pre-commit` framework:

```yaml
# .pre-commit-config.yaml
repos:
  - repo: https://github.com/gitleaks/gitleaks
    rev: v8.24.2
    hooks:
      - id: gitleaks
```

Or run `gitleaks protect --staged --verbose` directly in `.git/hooks/pre-commit`.

### 2. Server-Side Push Protection (`pre-receive`)

Client hooks are trivially bypassed with `--no-verify` or web UI edits. Self-hosted servers should scan incoming pack objects in a `pre-receive` hook using `gitleaks` or `trufflehog` before updating refs:

```bash
#!/usr/bin/env bash
set -euo pipefail

ZERO_OID="0000000000000000000000000000000000000000"
TMP_DIR=$(mktemp -d)
trap 'rm -rf "$TMP_DIR"' EXIT

while read -r old_oid new_oid ref_name; do
  if [ "$new_oid" = "$ZERO_OID" ]; then
    continue
  fi

  if [ "$old_oid" = "$ZERO_OID" ]; then
    RANGE="$new_oid --not --all"
  else
    RANGE="${old_oid}..${new_oid}"
  fi

  # Extract patches for new commits and scan via stdin
  if ! git log -p "$RANGE" | gitleaks stdin --no-banner --exit-code 1; then
    echo "ERROR: Push to $ref_name rejected: secret detected in commit history." >&2
    exit 1
  fi
done
```

Managed forges provide equivalent native **Push Protection** (GitHub Secret Scanning Push Protection, GitLab Secret Push Protection) that blocks the `git push` synchronously and displays the file, line, and secret type to the developer.

### 3. CI and Full-History Auditing

Run `trufflehog` in CI on pull requests and scheduled full-history scans to catch secrets introduced before rules were updated or via newly added detectors:

```bash
trufflehog git file://. --since-commit main --only-verified --fail
```

## Incident Response Runbook: When a Secret Leaks

> [!CAUTION]
> **Revoke and rotate the credential before rewriting Git history.** If a secret was pushed to a shared or public repository, assume it has already been copied. Rewriting history without rotation leaves the attacker holding a working key.

Execute remediation in strict order:

1. **Revoke and rotate**: Invalidate the exposed key/token/certificate in the target provider (IAM, SaaS dashboard, PKI) and issue a replacement via a secrets manager. Check provider audit logs for unauthorized usage during the exposure window.
2. **Rewrite history with `git-filter-repo`**: Replace `git filter-branch` (deprecated) and BFG with `git-filter-repo`, which is faster, safer, and preserves tag/ref integrity:

```bash
# Install git-filter-repo, then work on a fresh mirror clone
git clone --mirror git@forge.example.org:org/repo.git repo-clean.git
cd repo-clean.git

# Replace the leaked secret string across every blob in all branches and tags
cat <<'EOF' > /tmp/replacements.txt
AKIAIOSFODNN7EXAMPLE==>***REDACTED***
EOF

git filter-repo --replace-text /tmp/replacements.txt
rm -f /tmp/replacements.txt

# Force-push all rewritten refs
git push --force --all
git push --force --tags
```

3. **Purge unreachable objects and cached refs**: Force-pushing does not immediately delete the old blobs on the server. Run `git reflog expire --expire=now --all && git gc --prune=now --aggressive` on self-hosted servers, or contact forge support to purge cached pull request refs and views.
4. **Re-clone developer workstations**: Instruct contributors to delete local clones and re-clone freshly rather than merging rewritten history back in.

## Eliminating Static Secrets with OIDC and Encrypted Config

The strongest secret detection strategy is removing long-lived static secrets from workflows altogether:

- **OIDC Workload Identity Federation**: Configure GitHub Actions, GitLab CI, or Buildkite to present a signed OIDC JWT to AWS STS, GCP Workload Identity, Azure AD, or HashiCorp Vault. The CI job receives a 15-minute scoped credential with zero static secrets stored in repository settings.
- **Encrypted-at-rest configuration (`SOPS` + `age`/KMS)**: When GitOps repositories must store encrypted values alongside manifests, encrypt only the secret values with Mozilla SOPS backed by cloud KMS or `age` keys—never plaintext files—and validate via a pre-commit hook that unencrypted files matching `*secret*.yaml` cannot be committed.

## Failure Modes and Pitfalls

- **Relying solely on client-side pre-commit hooks**: One `git commit --no-verify` or emergency hotfix from a fresh container bypasses workstation checks completely.
- **Missing secrets in commit messages, Git notes, or LFS objects**: Scanners configured to check only working-tree diffs miss secrets pasted into commit descriptions or compressed archives.
- **False-positive fatigue**: High-entropy UUIDs, Subresource Integrity (`sha384-...`) hashes, and test private keys flood alerts unless tuned with `.gitleaks.toml` allowlists scoped to specific paths or rule IDs.
- **Unrotated "cleaned" secrets**: Teams run `git-filter-repo`, see the CI scanner turn green, and skip rotating the key—leaving the credential active for anyone who already pulled the original commit.
