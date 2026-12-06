---
title: Dependency Scanning
---

# Dependency Scanning

Software Composition Analysis (SCA) identifies known vulnerabilities, unmaintained packages, and license risks across third-party dependencies referenced by a repository. Effective dependency scanning inspects resolved lockfiles and built artifacts rather than top-level manifests, filters noise using call-graph reachability, and enforces gates before vulnerable code reaches production branches.

## Manifests vs. Lockfiles vs. Built Artifacts

Scanning only top-level manifests (`package.json`, `pyproject.toml`, `Cargo.toml`, `go.mod`) misses the majority of your dependency surface because manifests specify version ranges (`^1.4.0`, `>=2.0`) rather than exact resolved transitive dependencies.

| Target | Visibility | Blind Spots |
| :--- | :--- | :--- |
| **Manifests** (`package.json`, `pyproject.toml`) | Direct dependencies and loose ranges | Misses transitive dependencies, exact versions, and integrity hashes |
| **Lockfiles** (`package-lock.json`, `uv.lock`, `Cargo.lock`, `go.sum`) | Full resolved dependency graph and hashes | Misses OS packages, vendored C/C++ code, and build-time binary injections |
| **Built Artifacts / Containers** (OCI images, Go/Rust binaries) | Exact compiled/packaged dependencies and OS libraries | Runs later in CI; requires image build before feedback |

In production, run lockfile scanning on every pull request for fast feedback, and run artifact/container scanning on build outputs before pushing to registries.

## Vulnerability Databases and Identifiers

Modern scanners normalize advisories across ecosystems using standardized identifiers and schemas:

- **OSV (Open Source Vulnerabilities)**: An open JSON schema and distributed database (`osv.dev`) mapping advisories directly to ecosystem package names and exact affected commit/version ranges across Go, Rust, Python, npm, Maven, NuGet, and Linux distros.
- **GHSA (GitHub Advisory Database)** and **CVE / NVD**: CVE remains the canonical vulnerability identifier, while GHSA and ecosystem-specific databases (RustSec, PyPA Advisory DB, Go Vulnerability Database) provide faster triage and machine-readable version ranges.
- **EPSS (Exploit Prediction Scoring System)** and **KEV (CISA Known Exploited Vulnerabilities)**: Prioritize remediation based on real-world exploitation likelihood rather than raw CVSS severity scores alone. A CVSS 9.8 vulnerability in an unreachable dev dependency is lower risk than a CVSS 7.5 vulnerability in CISA KEV exposed on an ingress path.

## Reachability Analysis vs. Version Matching

Naive SCA tools flag every package in a lockfile that matches a vulnerable version range. In large dependency trees, 70–85% of flagged CVEs sit in functions or modules your application never calls or compiles.

Reachability-aware scanners construct a call graph from your source code into third-party symbols:

- **Go (`govulncheck`)**: Uses static call-graph analysis across your Go module and its dependencies, reporting separate findings for vulnerabilities in *called* functions versus *imported-only* packages.
- **Semgrep Supply Chain / Endor Labs / Snyk**: Perform AST and call-graph reachability across Python, JavaScript/TypeScript, Java, and Go to suppress or downgrade unreachable findings.

Run `govulncheck` directly in CI for Go repositories:

```bash
go install golang.org/x/vuln/cmd/govulncheck@latest
govulncheck ./...
```

```text
Vulnerability #1: GO-2025-3487
    Denial of service via malformed header parsing in golang.org/x/net/http2
  More info: https://pkg.go.dev/vuln/GO-2025-3487
  Module: golang.org/x/net
    Found in: golang.org/x/net@v0.33.0
    Fixed in: golang.org/x/net@v0.36.0
    Example traces found:
      #1: cmd/api/main.go:42:18: main.serve calls http2.ConfigureServer
```

## CI Pipeline Integration with OSV-Scanner and Trivy

For polyglot repositories, `osv-scanner` (backed by OSV.dev) and `trivy` inspect lockfiles, container filesystems, and SBOMs, outputting SARIF reports that integrate directly into forge security tabs and PR annotations.

A production GitHub Actions workflow scanning lockfiles and uploading SARIF results:

```yaml
name: Dependency Scan
on:
  pull_request:
  push:
    branches: [main]
  schedule:
    - cron: "0 6 * * *" # Catch newly disclosed CVEs against unchanged code

permissions:
  contents: read
  security-events: write

jobs:
  osv-scan:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683 # v4.2.2

      - name: Run OSV-Scanner
        uses: google/osv-scanner-action/osv-scanner-action@v1.9.2
        with:
          scan-args: |-
            --lockfile=package-lock.json
            --lockfile=go.mod
            --format=sarif
            --output=osv-results.sarif

      - name: Upload SARIF
        if: always()
        uses: github/codeql-action/upload-sarif@v3
        with:
          sarif_file: osv-results.sarif
```

Notice the `schedule` trigger: a repository's code does not need to change for a dependency to become vulnerable. Daily scheduled scans against `main` catch newly published CVEs immediately.

> [!TIP]
> Pin third-party GitHub Actions to full 40-character commit SHAs rather than mutable tags like `@v4` (as shown with `actions/checkout` above). Version tags can be force-pushed if an upstream action repository is compromised.

## Automated Dependency Updates and Cooldowns

Scanning detects vulnerabilities; automated update bots (Renovate, Dependabot) remediate them. However, blind auto-merging of newly published package versions introduces a different risk: installing a hijacked package minutes after an attacker publishes a malicious minor/patch release.

Configure **release cooldowns** (`minimumReleaseAge` in Renovate) so your repository waits 3–7 days before adopting non-security updates, giving registry security teams time to yank compromised releases:

```json
{
  "$schema": "https://docs.renovatebot.com/renovate-schema.json",
  "extends": ["config:recommended"],
  "minimumReleaseAge": "5 days",
  "internalChecksFilter": "strict",
  "vulnerabilityAlerts": {
    "enabled": true,
    "minimumReleaseAge": "0 days"
  },
  "packageRules": [
    {
      "matchUpdateTypes": ["minor", "patch"],
      "groupName": "non-major dependencies",
      "automerge": false
    }
  ]
}
```

> [!WARNING]
> Only enable `automerge: true` for ecosystems with strong test coverage, lockfile hash verification, and no arbitrary install scripts—or restrict automerge strictly to verified GitHub Actions SHA bumps and security advisories reviewed by maintainers.

## Failure Modes and Operational Pitfalls

- **Alert fatigue from unprioritized CVEs**: Failing PR builds on every `LOW` or `MEDIUM` transitive CVE in `devDependencies` trains engineers to ignore security checks or add blanket ignore rules. Gate PRs strictly on `HIGH`/`CRITICAL` reachable vulnerabilities in production dependencies or CISA KEV matches, and track lower-severity items asynchronously.
- **Uncommitted or stale lockfiles**: If developers edit `package.json` without regenerating `package-lock.json` (or run `npm install` instead of `npm ci` in CI), the scanner audits the old lockfile while CI installs newer, unscanned packages. Enforce lockfile sync in CI (`npm ci`, `uv sync --frozen`, `cargo build --locked`).
- **Ignoring CI/CD and build-toolchain dependencies**: Teams scan application code but ignore GitHub Actions, Terraform providers, Helm charts, and Dockerfile base images. Include `github-actions`, `terraform`, and container targets in your scanner configuration.
- **Unbounded ignore files**: Putting permanent `ignore` entries in `.osv-scanner.toml` or `.trivyignore` without an `ignoreUntil` expiration date leaves accepted risks invisible forever. Always require an expiry date and tracking issue for every suppressed advisory.
