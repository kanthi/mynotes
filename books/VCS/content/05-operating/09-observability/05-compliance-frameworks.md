---
title: Compliance Frameworks
---

# Compliance Frameworks

Regulated engineering organizations do not treat version control observability as optional telemetry; auditors treat it as primary evidence of Software Development Life Cycle (SDLC) controls. Whether preparing for **SOC 2 Type II**, **ISO/IEC 27001:2022**, **PCI-DSS v4.0**, or **SLSA v1.0 / NIST SSDF (SP 800-218)**, the core requirement is identical: prove continuously—not just at annual audit time—that every production change was authorized, reviewed, attributable, and tamper-evident.

## Control Mapping Across Major Frameworks

| Control Objective | SOC 2 / ISO 27001 | PCI-DSS v4.0 / NIST SSDF | VCS Configuration & Observability Evidence |
| :--- | :--- | :--- | :--- |
| **Segregation of Duties** | CC8.1 / A.8.32 | Req 6.5.3 / PW.4 | Branch protection requiring >= 1–2 independent approvals; author cannot approve own PR |
| **Strong Authentication** | CC6.1 / A.8.5 | Req 8.4 / PO.1 | SAML/OIDC SSO with phishing-resistant MFA; short-lived or scoped PATs; SSH key expiry |
| **Cryptographic Attribution** | CC6.2 / A.8.24 | PW.4 / RV.1 | Signed commits/tags (SSH or GPG) verified against identity directory |
| **Immutable Audit Trail** | CC7.2 / A.8.15 | Req 10.2–10.3 | WORM-archived audit logs capturing ref mutations, RBAC changes, and protection bypasses |
| **Build Provenance** | CC8.1 / A.8.25 | SLSA v1.0 Level 2–3 | Signed provenance attestations linking immutable commit OID to artifact digest |

## Automated Continuous Compliance Verification

Manual screenshots of repository settings fail Type II audits because they only prove configuration at a single instant. Instead, run a scheduled compliance scanner against your VCS API (GitHub, GitLab, or Forgejo/Gitea) that verifies branch protection, approval counts, and force-push restrictions across every production repository and emits structured evidence.

The following Python script audits GitHub/Forgejo-compatible branch protection endpoints and exits non-zero on policy drift:

```python
#!/usr/bin/env python3
"""Audit default-branch protection compliance across repositories via REST API."""

import json
import os
import sys
import urllib.error
import urllib.request


def api_get(base_url: str, path: str, token: str) -> dict | list:
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}{path}",
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": "vcs-compliance-auditor/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def check_repo_protection(base_url: str, owner: str, repo: str, branch: str, token: str) -> list[str]:
    findings: list[str] = []
    try:
        rule = api_get(base_url, f"/repos/{owner}/{repo}/branches/{branch}/protection", token)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return [f"No branch protection configured on {branch}"]
        return [f"API error {exc.code} inspecting protection"]

    reviews = rule.get("required_pull_request_reviews") or {}
    if reviews.get("required_approving_review_count", 0) < 1:
        findings.append("required_approving_review_count < 1")
    if not reviews.get("dismiss_stale_reviews", False):
        findings.append("dismiss_stale_reviews disabled")
    if rule.get("allow_force_pushes", {}).get("enabled", False):
        findings.append("allow_force_pushes enabled")
    if not rule.get("enforce_admins", {}).get("enabled", False):
        findings.append("enforce_admins disabled (admin bypass allowed)")

    return findings


def main() -> int:
    base_url = os.environ.get("VCS_API_URL", "https://api.github.com")
    token = os.environ.get("VCS_AUDIT_TOKEN", "")
    org = sys.argv[1] if len(sys.argv) > 1 else ""
    if not token or not org:
        print(f"Usage: VCS_AUDIT_TOKEN=... {sys.argv[0]} <org>", file=sys.stderr)
        return 2

    repos = api_get(base_url, f"/orgs/{org}/repos?per_page=100", token)
    non_compliant = 0
    for r in repos:
        if r.get("archived"):
            continue
        name = r["name"]
        branch = r.get("default_branch", "main")
        findings = check_repo_protection(base_url, org, name, branch, token)
        status = "PASS" if not findings else "FAIL"
        print(json.dumps({"repo": f"{org}/{name}", "branch": branch, "status": status, "findings": findings}))
        if findings:
            non_compliant += 1

    return 1 if non_compliant else 0


if __name__ == "__main__":
    sys.exit(main())
```

> [!NOTE]
> Archive the JSON output of daily compliance scans alongside your WORM audit logs. During a SOC 2 Type II sampling period, auditors ask for population-wide evidence across the full 6–12 month window rather than point-in-time exports.

## Compliant History Rewrites (Secret Scrubbing)

Compliance frameworks require revoking and purging accidentally committed credentials, yet force-pushing a protected branch violates change-management rules. Resolve this conflict with a documented exception workflow:

1. **Revoke the credential first**: Rotate the leaked key immediately; scrubbing Git history never neutralizes an already-exposed secret.
2. **Rewrite history cleanly**: Use `git filter-repo` (never `git filter-branch`) in an isolated clone.
3. **Log the temporary bypass**: Record the incident ticket ID, the exact time window `enforce_admins` or `allow_force_pushes` was toggled, and the `old_oid -> new_oid` mapping in the immutable audit log.
4. **Restore protection and verify**: Re-enable branch protection immediately and confirm via the automated compliance scanner.

## Failure Modes in Compliance Automation

- **Compliance theater via silent admin bypass**: Configuring `required_approving_review_count: 2` while leaving `enforce_admins: false` allows any repository admin to push directly to `main` without triggering a review. Treat every admin bypass event as a high-severity alert routed to security operations.
- **Orphaned bot tokens surviving offboarding**: Integrating CI/CD with a human user's Personal Access Token instead of a short-lived GitHub App, OIDC federated identity, or scoped service account creates unattributable commits and lingering access after employee departure.
- **Unverified SLSA provenance on shared runners**: Generating build attestations on persistent, multi-tenant CI runners allows a compromised PR job to tamper with signing keys or cached build layers. Enforce ephemeral, isolated runners for SLSA Level 2+ builds.
