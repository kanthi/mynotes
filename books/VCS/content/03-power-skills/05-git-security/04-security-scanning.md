---
title: Security Scanning
---

# Security Scanning

Preventing credentials, private keys, and vulnerable dependencies from reaching shared branches requires automated scanning at three enforcement points: **pre-commit** (developer workstation), **push-protection** (Git server `pre-receive` hook), and **CI/CD full-history & diff scanning**. Relying on a single layer leaves blind spots: local hooks can be bypassed with `--no-verify`, while CI scans run *after* the secret has already been written to the remote object store.

## Multi-Layer Scanning Architecture

```text
  [1] Developer Workstation        [2] Git Server Gate           [3] CI / Scheduled Audit
  pre-commit + gitleaks protect    pre-receive / Push Protection  gitleaks / trufflehog on PRs & --all
         │                                │                                │
   Blocks before                    Rejects push before              Catches --no-verify bypasses,
   git commit creates               refs update on                   old history leaks, and
   local blob                       origin server                    newly added secret rules
```

## Local Pre-Commit Scanning with Gitleaks

**Gitleaks** and **TruffleHog** are the two standard secret scanners in 2025–2026:
- **Gitleaks** excels at fast regex + Shannon-entropy scanning of staged diffs and Git history with low memory overhead.
- **TruffleHog** adds **active credential verification** (testing whether a detected AWS key, GitHub token, or Slack webhook is actually live against the provider API), dramatically reducing false positives in legacy repositories.

### Configuring `pre-commit` with Gitleaks

Add `.pre-commit-config.yaml` to the repository root:

```yaml
repos:
  - repo: https://github.com/gitleaks/gitleaks
    rev: v8.24.0
    hooks:
      - id: gitleaks
        args: ["--verbose"]
```

Install and test the hook locally:

```bash
pre-commit install
gitleaks protect --staged --verbose
```

### Suppressing False Positives Safely

Test fixtures often contain synthetic keys (such as `AKIAIOSFODNN7EXAMPLE` in documentation or unit tests). Never disable Gitleaks globally; instead, use a repository-level `.gitleaks.toml` allowlist scoped to exact test paths or specific commit hashes:

```toml
title = "Repository Gitleaks Configuration"

[extend]
useDefault = true

[allowlist]
description = "Allow synthetic test fixtures only under testdata/"
paths = [
  '''^tests/testdata/fake_keys\.json$''',
]
regexes = [
  '''AKIAIOSFODNN7EXAMPLE''',
]
```

> [!WARNING]
> Never use `# gitleaks:allow` inline comments indiscriminately across production code. Require CODEOWNERS review on `.gitleaks.toml` changes so an accidental or malicious allowlist rule cannot silently disable secret scanning for the entire repository.

## Server-Side Push Protection (`pre-receive`)

Because any developer (or automated agent) can run `git commit --no-verify`, the authoritative enforcement gate must run on the **Git server** inside a `pre-receive` hook or via your forge's native Push Protection (GitHub Secret Scanning Push Protection, GitLab Secret Push Protection).

A `pre-receive` hook receives `<oldrev> <newrev> <refname>` on standard input and inspects only the newly pushed commits before updating any ref:

```bash
#!/usr/bin/env bash
set -euo pipefail

ZERO_OID="0000000000000000000000000000000000000000"

while read -r oldrev newrev refname; do
  # Skip branch deletions
  if [ "$newrev" = "$ZERO_OID" ]; then
    continue
  fi

  # For new branches, scan commits reachable from newrev but not existing branches
  if [ "$oldrev" = "$ZERO_OID" ]; then
    range="$newrev --not --all"
  else
    range="${oldrev}..${newrev}"
  fi

  # Scan only the incoming commit range with gitleaks
  if ! gitleaks git --log-opts="$range" --no-banner --exit-code 1; then
    echo "PUSH REJECTED: Secret detected in incoming commits for $refname" >&2
    exit 1
  fi
done
```

> [!NOTE]
> On a bare server repository, `gitleaks git --log-opts="..."` reads directly from the Git object database without requiring a checked-out working tree, keeping `pre-receive` latency low even on large repositories.

## Full-History Audits and CI Verification

When onboarding an existing repository or updating detection rules, scan the entire Git history to surface legacy leaks, then integrate incremental PR scanning into CI:

```bash
# Scan full history with Gitleaks and output a SARIF report for code-scanning dashboards
gitleaks git --report-format sarif --report-path gitleaks-results.sarif

# Scan full history with TruffleHog and report only verified live credentials
trufflehog git file://. --only-verified --json
```

### Handling Scanner Performance on Large Monorepos

Running a full-history scan on every pull request times out on multi-gigabyte monorepos. In CI:

1. **On Pull Requests**: Scan only the PR commit range (`--log-opts="${BASE_SHA}..${HEAD_SHA}"`).
2. **Nightly Scheduled Job**: Run a full-history scan (`--only-verified` with TruffleHog) on a cached mirror to catch newly added detector rules against historical commits.

## Complementary Security Checks in the Git Pipeline

Secret scanning catches leaked credentials, but production repositories also need two adjacent checks in the same pipeline:

- **Sensitive File-Type Blocking**: Reject accidental commits of `.pem`, `.p12`, `.pfx`, `.kdbx`, or `.env` files by path pattern in `pre-commit` (`detect-private-key`, `forbid-new-submodules`) and `pre-receive` before inspecting file contents.
- **Dependency & SAST Triggers**: Run lockfile vulnerability scanning (such as `osv-scanner` or `trivy fs`) on commits modifying `go.sum`, `package-lock.json`, `Cargo.lock`, or `flake.lock` so compromised upstream packages are flagged before merge.
