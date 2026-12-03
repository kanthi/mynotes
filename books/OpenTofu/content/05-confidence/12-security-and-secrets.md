---
title: Security Best Practices and Secrets Management
---

# Security Best Practices and Secrets Management

OpenTofu sits at the center of your cloud control plane: it holds high-privilege credentials to create, modify, and destroy production infrastructure, and its state files record every managed resource attribute—including passwords, API tokens, and private keys—unless explicitly protected. Securing an OpenTofu workflow requires defense across four boundaries: **workload identity** (eliminating static cloud keys), **state encryption and access control**, **secret lifecycle handling**, and **supply-chain integrity**.

## Eliminating Static Cloud Credentials with OIDC

Never store long-lived `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` pairs or static GCP service account JSON keys in CI/CD secrets. Configure OpenID Connect (OIDC) workload identity federation so your CI runner exchanges a short-lived, branch-scoped JWT for temporary cloud credentials at run time:

- **Scope trust policies tightly**: Restrict the OIDC `sub` claim to specific repositories, branches (`refs/heads/main`), or protected environments (`environment:production`).
- **Separate plan and apply roles**: Grant pull-request `plan` jobs a read-only role (plus minimal state-lock permissions if required) and reserve write/admin roles exclusively for protected `apply` jobs on `main`.

```hcl
# Example AWS IAM trust policy condition for GitHub Actions OIDC
data "aws_iam_policy_document" "github_apply_trust" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [aws_iam_openid_connect_provider.github.arn]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:aud"
      values   = ["sts.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "token.actions.githubusercontent.com:sub"
      values   = ["repo:my-org/infra:environment:production"]
    }
  }
}
```

## Client-Side State and Plan Encryption

Even with server-side bucket encryption (SSE-S3 / SSE-KMS) and TLS in transit, anyone with `s3:GetObject` permissions or access to a CI artifact cache can read plaintext state and saved `tfplan` binaries. OpenTofu supports native **client-side encryption** for both state files and plan files using a `terraform { encryption { ... } }` block.

```hcl
terraform {
  encryption {
    key_provider "aws_kms" "state_key" {
      kms_key_id = "arn:aws:kms:us-east-1:123456789012:key/12345678-aaaa-bbbb-cccc-123456789012"
      region     = "us-east-1"
    }

    method "aes_gcm" "encrypted" {
      keys = key_provider.aws_kms.state_key
    }

    state {
      method   = method.aes_gcm.encrypted
      enforced = true
    }

    plan {
      method   = method.aes_gcm.encrypted
      enforced = true
    }
  }
}
```

### Rotating Keys Without Downtime (`fallback`)

When migrating from unencrypted state or rotating to a new KMS key, configure a `fallback` block so OpenTofu can decrypt existing state with the old method (or `method.unencrypted`) and re-encrypt it with the new method on the next write:

```hcl
terraform {
  encryption {
    key_provider "aws_kms" "new_key" {
      kms_key_id = "arn:aws:kms:us-east-1:123456789012:key/new-key-id"
      region     = "us-east-1"
    }

    method "aes_gcm" "new_method" {
      keys = key_provider.aws_kms.new_key
    }

    method "unencrypted" "migration" {}

    state {
      method = method.aes_gcm.new_method
      fallback {
        method = method.unencrypted.migration
      }
      enforced = false
    }
  }
}
```

Once every workspace has been refreshed and re-encrypted, remove `fallback` and set `enforced = true`.

> [!WARNING]
> Never lose access to the `key_provider` (or passphrase for `pbkdf2`) used to encrypt state. Client-side encryption happens before data reaches the backend; neither your cloud provider nor the OpenTofu CLI can recover state without the decryption key.

## Secrets Management: `sensitive` vs. Ephemeral and Write-Only

Marking a variable or output `sensitive = true` only redacts its value from CLI stdout/stderr logs—**it does not keep the secret out of `terraform.tfstate` or `tfplan` files**. Treat `sensitive = true` as log hygiene, not secret storage.

To keep credentials out of state and plan artifacts completely:

1. **Prefer IAM / Workload Identity over static secrets**: Use IAM roles, IRSA/Pod Identity, and managed identities so applications authenticate without passwords.
2. **Generate secrets outside OpenTofu or use ephemeral + write-only attributes**: When a resource requires a password or API key (such as an RDS master password or Vault secret), use `ephemeral` values paired with write-only attributes (`*_wo` and `*_wo_version`). See [Ephemeral Values and Write-Only Attributes](12a-ephemeral-values-and-write-only-attributes.md) for full implementation details.
3. **Never commit `.tfvars` secrets or `tfplan` files**: Add `*.tfvars`, `*.tfstate*`, and `*.tfplan` to `.gitignore`, and never upload unencrypted `tfplan` binaries as public CI artifacts.

## Supply-Chain and Provider Integrity

OpenTofu executes provider and module code with full access to your runner environment. Harden the supply chain before `tofu init` runs:

- **Commit `.terraform.lock.hcl`**: Pin exact provider versions and SHA-256 hashes for all target platforms (`linux_amd64`, `linux_arm64`, `darwin_arm64`) using `tofu providers lock`. Always run `tofu init -locked=true` (or `-lockfile=readonly`) in CI.
- **Pin module sources to immutable Git commit SHAs or verified OCI digests**: Avoid mutable branch refs (`?ref=main`) for external modules; use full 40-character commit hashes (`?ref=a1b2c3d4...`) or signed OCI registry artifacts (see [OCI Registries and Air-Gapped Mirrors](../03-providers-and-state/08-oci-registries-and-airgapped-mirrors.md)).
- **Verify provider signatures**: OpenTofu verifies PGP signatures against the OpenTofu Registry by default; in air-gapped environments, mirror both the binaries and their signature/checksum metadata rather than disabling verification.

## Security Checklist for Production Roots

| Control | Implementation | Prevents |
| :--- | :--- | :--- |
| **Workload Identity** | OIDC federation with branch/env `sub` conditions | Long-lived credential leakage |
| **Least-Privilege Roles** | Read-only role for `plan`; protected role for `apply` | Unreviewed PRs mutating production |
| **Client-Side Encryption** | `encryption { state { ... } plan { ... } }` with KMS | Plaintext secrets exposed in S3/GCS or CI caches |
| **Zero-State Secrets** | `ephemeral` blocks + `*_wo` write-only attributes | Passwords persisted in state JSON |
| **Lockfile Enforcement** | Committed `.terraform.lock.hcl` + `-lockfile=readonly` | Tampered or hijacked provider binaries |
| **Immutable Modules** | Commit-SHA or OCI digest pins | Upstream module supply-chain compromise |
