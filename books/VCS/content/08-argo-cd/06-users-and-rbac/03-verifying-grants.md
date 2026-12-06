---
title: Verifying Grants
---

# Verifying Grants

Never test RBAC policies by logging in as a user and clicking through the Web UI until something breaks. Argo CD provides built-in CLI commands to evaluate `argocd-rbac-cm` and `AppProject` rules offline before applying them to a cluster, and to test live grants against the API server afterward.

## Offline Validation with `argocd admin settings rbac`

The `argocd admin settings rbac` subcommand runs the exact Casbin evaluator used by the Argo CD API server without touching a live cluster. It catches syntax errors, verifies `deny` overrides, and confirms least-privilege boundaries in CI pull requests.

### Syntax Validation

Check a local `argocd-rbac-cm.yaml` file (or a raw `policy.csv` file) for malformed `p` or `g` lines:

```bash
argocd admin settings rbac validate --policy-file argocd-rbac-cm.yaml
```

If every line is valid, the command exits `0` with no error output. If a line has the wrong number of fields or an invalid action/resource, it exits non-zero and prints the offending line.

### Testing Specific Permissions with `can`

Use `argocd admin settings rbac can` to ask whether a subject (local user, OIDC group, or role) can perform an action on a specific object:

```bash
argocd admin settings rbac can <subject> <action> <resource> <object> \
  --policy-file argocd-rbac-cm.yaml
```

Test both positive grants (what should succeed) and negative boundaries (what must be denied):

```bash
# Should print "Yes" and exit 0
argocd admin settings rbac can ci-deployer sync applications web/frontend \
  --policy-file argocd-rbac-cm.yaml

# Should print "No" and exit 1
argocd admin settings rbac can ci-deployer delete applications web/frontend \
  --policy-file argocd-rbac-cm.yaml

# Test an external OIDC group
argocd admin settings rbac can github:web-team create exec web/frontend \
  --policy-file argocd-rbac-cm.yaml
```

By default, `argocd admin settings rbac can` reads `policy.default` from the ConfigMap file. You can override it on the command line with `--default-role` to test worst-case fallback behavior:

```bash
argocd admin settings rbac can unknown-user get applications web/frontend \
  --policy-file argocd-rbac-cm.yaml \
  --default-role ""
```

> [!TIP]
> Add `argocd admin settings rbac validate` and a small matrix of `argocd admin settings rbac can` assertions to your GitOps CI pipeline. Treating RBAC assertions like unit tests prevents accidental privilege escalation when teams submit PRs to `argocd-rbac-cm`.

### Testing Against the Live Cluster ConfigMap

To evaluate the policy currently active in the `argocd` namespace without exporting files manually, pass `--namespace argocd` (using your current `kubectl` context):

```bash
argocd admin settings rbac can alice sync applications fintech/payments \
  --namespace argocd
```

## Live Verification Against the API Server

Offline validation only checks `argocd-rbac-cm`. It does not verify that a user's JWT actually contains the expected `groups` claim from your OIDC provider, nor does it evaluate `AppProject` `spec.roles` unless you test against the live API server.

### Inspecting Your Active Identity and Claims

Log in as the target user (or pass their API token via `--auth-token`) and inspect what the API server sees:

```bash
argocd account get-user-info
```

```text
Logged In: true
Username: alice
Issuer: https://argocd.example.com/api/dex
Groups:
- github:web-team
- github:all-employees
```

If `Groups` is empty when using SSO, the problem is in your Dex connector, OIDC provider group claim mapping, or `scopes` in `argocd-rbac-cm`—not in your `p` and `g` lines.

### Live `can-i` Check

The `argocd account can-i` command queries the running Argo CD API server over gRPC/HTTP using your current session token (or `--auth-token`):

```bash
# Test with a specific CI token without overwriting your local ~/.config/argocd/config
CI_TOKEN=$(argocd account generate-token --account ci-deployer --expires-in 1h)

argocd account can-i sync applications web/frontend --auth-token "$CI_TOKEN"
# Output: yes

argocd account can-i delete applications web/frontend --auth-token "$CI_TOKEN"
# Output: no
```

Because `argocd account can-i` hits the live API server, it evaluates the full chain:

1. JWT signature and expiration (`accounts.<name>.enabled`, `passwordMtime`).
2. `scopes` claim extraction.
3. Global `argocd-rbac-cm` `p` and `g` lines.
4. `AppProject` `spec.roles` policies.

## Troubleshooting Denied Requests

When `argocd account can-i` returns `no` unexpectedly, isolate the layer that rejected it:

1. **Token validity:** Run `argocd account get-user-info --auth-token "$TOKEN"`. If `Logged In: false` or `401 Unauthorized` appears, the account is disabled, the token expired, or `passwordMtime` invalidated it.
2. **Claim mismatch:** Compare the `Username` and `Groups` printed by `get-user-info` against the first field of your `g` lines. Group names are case-sensitive (`Org:Team` does not match `org:team`).
3. **Global vs. Project scope:** Run `argocd admin settings rbac can` offline against `argocd-rbac-cm`. If offline says `Yes` but live `can-i` says `No`, check for a `deny` rule in an `AppProject` or verify that `argocd-server` has reloaded the updated ConfigMap.
4. **Resource and object format:** Confirm that application checks use `<project>/<app>` (for example `web/frontend`, not just `frontend`).
